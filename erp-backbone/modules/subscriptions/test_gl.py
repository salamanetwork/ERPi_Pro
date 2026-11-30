from datetime import date,timedelta
from decimal import Decimal as D
from io import StringIO
from unittest.mock import patch
from django.core.management import call_command
from django.db.models import Sum
from django.test import TestCase
from django.utils import timezone
from accounting.models import Account, Ledger, Period, Line
from backbone.models import Site, OutboxEvent
from backbone.validation import Problem
from billing_core.models import Invoice,Receipt
from parties.models import Party
from . import engine, gl
from .models import (Adjustment,Contract,Plan,PlanVersion,SubscriptionGLMapping,
                     SubscriptionGLPosting as Posting, SubscriptionRevenueSchedule as Schedule)

class RevenueTests(TestCase):
    def setUp(self):
        self.site=Site.objects.create(name='Test Site A')
        self.ledger=Ledger.objects.get(pk=1)
        self.ledger.activated_at=timezone.now()
        self.ledger.save()
        self.start=date(2028,4,1)
        self.period=Period.objects.create(ledger=self.ledger,start=self.start,end=date(2028,8,31))
        party=Party.objects.create(site=self.site,name_en='Subscriber')
        plan=Plan.objects.create(site=self.site,code='REV',name_en='Standard')
        self.v=PlanVersion.objects.create(plan=plan,version=1,currency='AED',price=D('300'),setup=D('50'),tax=D('5'),interval='monthly')
        self.contract=Contract.objects.create(site=self.site,party=party,version=self.v,zone='UTC',
            start=self.start,next_date=self.start,anchor=self.start,status='active')
        self.mapping=SubscriptionGLMapping.objects.create(site=self.site,**{
            field:Account.objects.create(ledger=self.ledger,code='SUB'+field,name=field,kind=kind,detail=True)
            for field,kind in gl.KINDS.items()})
        clock=patch('subscriptions.engine.today',return_value=self.start)
        self.billclock=clock.start()
        self.addCleanup(clock.stop)
        clock=patch('subscriptions.gl.today',return_value=self.start)
        self.clock=clock.start()
        self.addCleanup(clock.stop)
        self.c=engine.bill(self.contract.pk,self.start)

    def sync(self,days=0):
        self.clock.return_value=self.start+timedelta(days=days)
        return gl.sync(self.c.pk)

    def balance(self,field):
        return Line.objects.filter(account=getattr(self.mapping,field)).aggregate(s=Sum('amount'))['s'] or D(0)

    def receipt(self,value):
        r=Receipt.objects.create(site=self.site,invoice=self.c.invoice,number='RCT',amount=value)
        Receipt.objects.filter(pk=r.pk).update(created_at=timezone.make_aware(timezone.datetime(2028,4,1)))
        return r

    def test_invoice_matrix(self):
        self.sync()
        self.assertEqual([self.balance(k) for k in ('receivable','deferred','setup','vat')],[D('367.50'),-300,-50,D('-17.50')])
    def test_invoice_replay(self):
        self.sync();self.sync()
        self.assertEqual(Posting.objects.count(),1)
    def test_before_elapsed_service(self):
        self.assertEqual(self.sync().recognized,0)
    def test_elapsed_days(self):
        self.assertEqual(self.sync(10).recognized,100)
    def test_cutoff_replay(self):
        self.sync(3);self.sync(3)
        self.assertEqual(Posting.objects.filter(key__startswith='gl:sub_rev:').count(),3)
    def test_final_cent(self):
        # May is a 31-day cycle.
        self.billclock.return_value=self.c.end
        self.c=engine.bill(self.contract.pk,self.c.end)
        self.clock.return_value=self.c.end
        self.assertEqual(gl.sync(self.c.pk).recognized,300)
        self.assertEqual(self.balance('deferred'),0)
    def test_closed_period(self):
        self.period.closed_at=timezone.now();self.period.save()
        self.assertEqual(self.sync().warning,'finance_period_closed')
        self.assertFalse(Posting.objects.exists())
    def test_missing_mapping(self):
        self.mapping.delete()
        self.assertEqual(self.sync().warning,'subscription_gl_mapping_missing')
        self.assertEqual(self.c.invoice.total,D('367.50'))
    def test_invalid_type(self):
        self.mapping.bank=self.mapping.vat;self.mapping.save()
        self.assertEqual(self.sync().warning,'invalid_gl_account')
    def test_duplicate_accounts(self):
        self.mapping.bank=self.mapping.receivable;self.mapping.save()
        self.assertEqual(self.sync().warning,'distinct_gl_accounts_required')
    def test_currency_mismatch(self):
        from accounting.models import Currency
        Currency.objects.filter(code='AED').update(active=False)
        self.ledger.currency='USD';self.ledger.save()
        self.assertEqual(self.sync().warning,'inactive_billing_currency')
    def test_partial_receipt(self):
        self.receipt('100');self.sync()
        self.assertEqual(self.balance('receivable'),D('267.50'))
    def test_multiple_receipts(self):
        self.receipt('100');r=self.receipt('267.50');self.sync();self.sync()
        self.assertEqual(self.balance('receivable'),0)
        self.assertTrue(Posting.objects.filter(key=f'gl:sub_rcpt:{r.pk}').exists())
    def test_credit_tax(self):
        Adjustment.objects.create(contract=self.contract,version=self.v,effective=self.start,amount=-100,remaining=-105,tax=5)
        self.sync()
        self.assertEqual(self.balance('vat'),D('-12.50'))
        self.assertEqual(self.balance('receivable'),D('262.50'))
    def test_downgrade_pacing(self):
        Adjustment.objects.create(contract=self.contract,version=self.v,effective=self.start+timedelta(days=20),amount=-50,remaining=D('-52.50'),tax=5)
        self.assertEqual(self.sync(30).recognized,250)
        self.assertEqual(self.balance('deferred'),0)
    def test_full_credit_cycle(self):
        Adjustment.objects.create(contract=self.contract,version=self.v,effective=self.start,amount=-300,remaining=-315,tax=5)
        self.sync(30)
        self.billclock.return_value=self.c.end
        cycle=engine.bill(self.contract.pk,self.c.end)
        self.assertIsNone(cycle.invoice_id)
        gl.sync(cycle.pk)
        self.assertEqual(self.balance('receivable'),D('367.50'))
    def test_void_reverses_setup_and_vat(self):
        self.sync()
        Invoice.objects.filter(pk=self.c.invoice_id).update(status='void')
        e=OutboxEvent.objects.create(module='billing_core',event='invoice.void',object_id=self.c.invoice_id,key='test:void')
        OutboxEvent.objects.filter(pk=e.pk).update(created_at=timezone.make_aware(timezone.datetime(2028,4,1)))
        self.sync()
        self.assertEqual(self.balance('setup'),0)
        self.assertEqual(self.balance('receivable'),0)
        self.assertIsNotNone(Posting.objects.get(key__startswith='gl:sub_void').entry.reversal_of_id)
    def test_recognized_void_guard(self):
        self.sync(1)
        with self.assertRaisesMessage(Problem,'already_recognized'):gl.protect_void(self.c.invoice)
    def test_dry_run(self):
        call_command('backfill_subscription_gl',site=self.site.name,dry_run=True,stdout=StringIO())
        self.assertFalse(Posting.objects.exists())
        self.assertFalse(Schedule.objects.exists())
    def test_backfill_replay(self):
        for _ in range(2):call_command('backfill_subscription_gl',site=self.site.name,stdout=StringIO())
        self.assertEqual(Posting.objects.count(),1)
    def test_site_isolation(self):
        other=Site.objects.create(name='Second')
        call_command('backfill_subscription_gl',site=other.name,stdout=StringIO())
        self.assertFalse(Posting.objects.exists())
    def test_trial_balance(self):
        self.receipt('30');self.sync(3)
        for p in Posting.objects.all():
            self.assertEqual(p.entry.lines.aggregate(total=Sum('amount'))['total'],0)
        self.assertEqual(self.balance('bank'),30)
        self.assertEqual(self.balance('deferred'),-270)

    def test_period_reopened_posts_once(self):
        self.period.closed_at=timezone.now();self.period.save()
        self.sync(1)
        self.period.closed_at=None;self.period.save()
        self.assertEqual(self.sync(1).warning,'')
        self.assertEqual(self.balance('revenue'),-10)

    def test_void_does_not_block_other_documents(self):
        self.sync(1)
        self.billclock.return_value=self.c.end
        other=engine.bill(self.contract.pk,self.c.end)
        gl.protect_void(other.invoice)

    def test_outbox_recovery_dispatch(self):
        from backbone.models import ModuleState
        from backbone.registry import MANIFESTS
        from backbone.module_events import publish, dispatch
        for name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=name,defaults={'enabled':True})
        publish('subscriptions','recognition.due',self.c.pk,'test:recognition:recovery')
        self.assertFalse(Posting.objects.exists())
        dispatch()
        self.assertTrue(Posting.objects.filter(key=f'gl:sub_inv:{self.c.invoice_id}').exists())
        dispatch()
        self.assertEqual(Posting.objects.count(),1)

    def test_sprint2_bill_idempotency_returns_same_cycle(self):
        self.billclock.return_value = self.c.end
        c1 = engine.bill(self.contract.pk, self.c.end)
        c2 = engine.bill(self.contract.pk, self.c.end)
        self.assertEqual(c1.pk, c2.pk)

    def test_sprint2_full_cycle_recognition_completes_cleanly(self):
        sched = self.sync(30)
        self.assertTrue(sched.complete)
        self.assertEqual(sched.warning, '')
        self.assertEqual(self.balance('deferred'), 0)

    def test_sprint2_sync_idempotency_no_duplicate_entries(self):
        self.sync(5)
        count_before = Posting.objects.count()
        self.sync(5)
        self.assertEqual(Posting.objects.count(), count_before)

    def test_foreign_currency_subscription_lifecycle_and_fx_settlement(self):
        from accounting.models import Currency, ExchangeRate

        Currency.objects.update_or_create(code='USD', defaults={'name': 'US Dollar', 'active': True})
        ExchangeRate.objects.update_or_create(
            ledger=self.ledger,
            from_currency='USD',
            to_currency='AED',
            effective_date=self.start,
            rate_type=ExchangeRate.RateType.SPOT,
            defaults={'rate': D('3.670000')},
        )
        ExchangeRate.objects.update_or_create(
            ledger=self.ledger,
            from_currency='USD',
            to_currency='AED',
            effective_date=self.start + timedelta(days=5),
            rate_type=ExchangeRate.RateType.SPOT,
            defaults={'rate': D('3.700000')},
        )
        usd_plan = Plan.objects.create(site=self.site, code='USD-PRO', name_en='USD Pro')
        usd_ver = PlanVersion.objects.create(
            plan=usd_plan, version=1, currency='USD', price=D('100.00'), setup=D('0.00'), tax=D('5.000'), interval='monthly'
        )
        usd_contract = Contract.objects.create(
            site=self.site,
            party=self.contract.party,
            version=usd_ver,
            zone='UTC',
            start=self.start,
            next_date=self.start,
            anchor=self.start,
            status='active',
        )
        fx_cycle = engine.bill(usd_contract.pk, self.start)
        self.assertEqual(fx_cycle.exchange_rate, D('3.670000'))
        self.assertEqual(fx_cycle.invoice.currency, 'USD')
        self.assertEqual(fx_cycle.invoice.total, D('105.00'))

        # Synchronize at start: AR = 105 * 3.67 = 385.35 AED, Deferred = -367.00 AED, VAT = -18.35 AED
        gl.sync(fx_cycle.pk)
        inv_entry = Posting.objects.get(key=f'gl:sub_inv:{fx_cycle.invoice_id}').entry
        self.assertEqual(inv_entry.currency, 'USD')
        self.assertEqual(inv_entry.exchange_rate, D('3.670000'))
        ar_line = inv_entry.lines.filter(account=self.mapping.receivable).aggregate(s=Sum('amount'))['s']
        self.assertEqual(ar_line, D('385.35'))

        # Receive full USD payment 5 days later at 3.70 -> Bank = 388.50 AED, AR cleared = -385.35 AED, FX-GAIN = -3.15 AED
        rcpt = Receipt.objects.create(site=self.site, invoice=fx_cycle.invoice, number='RCT-USD', amount=D('105.00'))
        Receipt.objects.filter(pk=rcpt.pk).update(
            created_at=timezone.make_aware(timezone.datetime(2028, 4, 6))
        )
        self.clock.return_value = self.start + timedelta(days=5)
        gl.sync(fx_cycle.pk)

        rcpt_entry = Posting.objects.get(key=f'gl:sub_rcpt:{rcpt.pk}').entry
        self.assertEqual(rcpt_entry.lines.aggregate(total=Sum('amount'))['total'], D('0.00'))
        gain_acct = Account.objects.get(ledger=self.ledger, code='FX-GAIN')
        gain_amount = rcpt_entry.lines.filter(account=gain_acct).aggregate(s=Sum('amount'))['s']
        self.assertEqual(gain_amount, D('-3.15'))

        # Complete full 30-day cycle recognition: deferred revenue cleared to 0.00 AED, revenue = -367.00 AED
        self.clock.return_value = self.start + timedelta(days=30)
        sched = gl.sync(fx_cycle.pk)
        self.assertTrue(sched.complete)
        self.assertEqual(sched.recognized, D('100.00'))
        cycle_entries = Posting.objects.filter(cycle=fx_cycle).values_list('entry_id', flat=True)
        def_bal = Line.objects.filter(entry_id__in=cycle_entries, account=self.mapping.deferred).aggregate(s=Sum('amount'))['s']
        rev_bal = Line.objects.filter(entry_id__in=cycle_entries, account=self.mapping.revenue).aggregate(s=Sum('amount'))['s']
        self.assertEqual(def_bal, D('0.00'))
        self.assertEqual(rev_bal, D('-367.00'))
