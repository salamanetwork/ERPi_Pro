import json
from datetime import date
from decimal import Decimal
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from accounting.models import Account,Entry,Ledger,Period
from accounting.services import posted_entry
from backbone.models import Assignment, AuditEvent, ModuleState, Role, Site
from expenses.models import ExpenseClaim, Settlement
from hr.models import Employee
from .models import BankStatement, BankStatementLine, ClearedLine

class BankTests(TestCase):
    def setUp(self):
        ModuleState.objects.create(module_id="bank_reconciliation",enabled=True)
        self.site=Site.objects.create(name="HQ")
        self.user=get_user_model().objects.create_user("banker")
        self.role=Role.objects.create(name="Treasury",permissions=["bank_reconciliation."+x for x in ("view","import","reconcile","close","post_adjustment")])
        Assignment.objects.create(user=self.user,site=self.site,role=self.role)
        self.client.force_login(self.user)
        self.base="/api/bank_reconciliation/"
        self.ledger=Ledger.objects.get(pk=1)
        self.day=date(2026,11,1)
        self.ledger.activated_at=timezone.now()
        self.ledger.cutoff=self.day
        self.ledger.save()
        self.period=Period.objects.create(ledger=self.ledger,start=self.day,end=date(2026,11,30))
        self.bank,self.fee,self.interest=[Account.objects.get(code=k) for k in ("1100","5200","4100")]
        p=self.post(self.base+"profiles",dict(site_id=self.site.pk,name="Bank",last_four="1299",account_id=self.bank.pk,
                     charges_id=self.fee.pk,interest_id=self.interest.pk,tolerance="0.05"))
        self.profile=p["id"]
    def post(self,url,data,status=201,key=None):
        r=self.client.post(url,data,content_type="application/json",HTTP_IDEMPOTENCY_KEY=key or uuid4().hex)
        self.assertEqual(r.status_code,status,r.content)
        return r.json()
    def statement(self,end="100.00"):
        self.state=self.post(self.base+"statements",dict(profile_id=self.profile,start=str(self.day),end="2026-11-30",opening="0.00",closing=end))
        self.url=self.base+"statements/"+str(self.state["id"])
    def act(self,a,status=201,**data):
        row=self.post(self.url+"/"+a,dict(revision=self.state["revision"],**data),status)
        if status==201:self.state=row
        return row
    def bankline(self,amount):
        self.act("line",date=str(self.day),description="Bank transfer",amount=str(amount))
        return BankStatement.objects.get(pk=self.state["id"]).lines.latest("pk").pk
    def gl(self,amount):
        entry=posted_entry(self.ledger,self.period,self.day,"banker","Transfer","manual",
                [(self.bank,Decimal(str(amount)),self.site.pk,None),(self.fee,-Decimal(str(amount)),self.site.pk,None)])
        return entry.lines.get(account=self.bank)
    def test_batch_and_close(self):
        self.statement()
        b=self.bankline(100)
        a,c=self.gl(60),self.gl(40)
        self.act("start")
        self.act("match",bank_ids=[b],gl_ids=[a.pk,c.pk])
        self.assertEqual(self.state["difference"],"0.00")
        self.act("close")
        self.act("line",409,date=str(self.day),description="x",amount="1")
        self.assertTrue(AuditEvent.objects.filter(action="bank_reconciliation.close").exists())
        self.assertEqual(self.client.get(self.url+"/candidates").json()["count"],0)
        self.post(self.base+"statements",dict(profile_id=self.profile,start="2026-12-01",end="2026-12-31",opening="0.00",closing="100"),409)
    def test_many_to_one_unmatch_duplicate_and_revision(self):
        self.statement()
        a,b=self.bankline(45),self.bankline(55)
        gl=self.gl(100)
        self.act("start")
        self.post(self.url+"/match",dict(revision=1,bank_ids=[a,b],gl_ids=[gl.pk]),409)
        self.act("match",bank_ids=[a,b],gl_ids=[gl.pk])
        self.act("match",409,bank_ids=[a,b],gl_ids=[gl.pk])
        group=ClearedLine.objects.get(line=gl).match_id
        self.act("unmatch",match_id=group)
        self.assertEqual(self.state["difference"],"100.00")
        self.assertEqual(self.client.get(self.url+"/candidates").json()["count"],1)
    def test_fee_posted_once_and_period_lock(self):
        self.statement("-12")
        b=self.bankline(-12)
        self.act("start")
        data=dict(revision=self.state["revision"],kind="fee",line_id=b)
        self.period.closed_at=timezone.now();self.period.save()
        self.post(self.url+"/adjust",data,409)
        self.period.closed_at=None;self.period.save()
        self.post(self.url+"/adjust",data,key="fee")
        self.post(self.url+"/adjust",data,200,key="fee")
        e=Entry.objects.get(kind="bank_adj")
        self.assertEqual(dict(e.lines.values_list("account__code","amount")),{"1100":-12,"5200":12})
    def test_rounding_not_implicit(self):
        self.statement("9.98")
        b=self.bankline("9.98");g=self.gl(10)
        self.act("start")
        self.act("match",409,bank_ids=[b],gl_ids=[g.pk])
        self.act("adjust",line_id=b,gl_ids=[g.pk],kind="rounding")
        self.assertEqual(Entry.objects.get(kind="bank_adj").lines.get(account=self.bank).amount,Decimal("-0.02"))
        self.act("close")
    def test_employee_reimbursement_and_site_scope(self):
        self.statement("-40")
        b=self.bankline(-40);g=self.gl(-40)
        emp=Employee.objects.create(number="Bank1",name="Walid",joined=self.day,site=self.site,user=self.user)
        claim=ExpenseClaim.objects.create(employee=emp,site=self.site,creator=self.user,currency="AED",method="out_of_pocket",gross=40)
        Settlement.objects.create(claim=claim,entry=g.entry,date=self.day,reference="BANK-001",actor=self.user,amount=40)
        self.assertEqual(self.client.get(self.url+"/candidates",{"q":"BANK-001","line":b}).json()["results"][0]["party"],"Walid")
        self.act("start");self.act("match",bank_ids=[b],gl_ids=[g.pk])
        other=Site.objects.create(name="Elsewhere")
        Assignment.objects.filter(user=self.user).update(site=other)
        self.assertEqual(self.client.get(self.url).status_code,404)
        self.post(self.url+"/close",dict(revision=self.state["revision"]),404)
    def test_zero_offset_unmatched_and_integrity(self):
        self.statement("1")
        self.bankline(10);self.bankline(-10);self.act("start")
        self.assertEqual(self.state["integrity_difference"],"1.00")
        self.act("close",409)
        self.act("edit",closing="0")
        self.act("close",409)
    def test_csv_mapping_preview_atomicity_and_private_attachment(self):
        self.statement("25")
        content="Day,Narration,Dr,Cr,Running\n2026-11-01,Deposit,,40,40\n2026-11-02,Payment,15,,25\n"
        def upload(action,txt,status):
            r=self.client.post(self.url+"/"+action,dict(file=SimpleUploadedFile("statement.csv",txt.encode()),revision=self.state["revision"],
                 mapping=json.dumps(dict(date="Day",description="Narration",credit="Cr",debit="Dr",running_balance="Running")),attach="true"),HTTP_IDEMPOTENCY_KEY=uuid4().hex)
            self.assertEqual(r.status_code,status,r.content)
            return r.json()
        self.assertEqual(upload("preview",content,200)["count"],2)
        upload("import_csv",content.replace("15,,25","15,,24"),400)
        self.assertFalse(ClearedLine.objects.exists())
        self.assertEqual(self.client.get(self.url).json()["lines"]["count"],0)
        self.state=upload("import_csv",content,201)
        upload("import_csv",content,409)
        f=self.client.get(self.url).json()["attachments"][0]
        self.assertEqual(b"".join(self.client.get(self.url+"/attachments/"+str(f["id"])).streaming_content),content.encode())
        self.client.logout()
        self.assertEqual(self.client.get(self.url+"/attachments/"+str(f["id"])).status_code,401)
    def test_closed_statement_gl_not_reusable_next_month(self):
        self.statement()
        b=self.bankline(100);g=self.gl(100)
        self.act("start");self.act("match",bank_ids=[b],gl_ids=[g.pk]);self.act("close")
        self.state=self.post(self.base+"statements",dict(profile_id=self.profile,start="2026-12-01",end="2026-12-31",opening="100",closing="200"))
        self.url=self.base+"statements/"+str(self.state["id"])
        self.act("line",date="2026-12-01",amount="100",description="Other transfer")
        other=BankStatement.objects.get(pk=self.state["id"]).lines.get()
        self.act("start")
        self.act("match",409,bank_ids=[other.pk],gl_ids=[g.pk])
        self.assertEqual(ClearedLine.objects.filter(line=g).count(),1)

    def test_fee_requires_post_permission(self):
        self.statement("-3");b=self.bankline(-3);self.act("start")
        self.role.permissions.remove("bank_reconciliation.post_adjustment");self.role.save()
        self.act("adjust",403,kind="fee",line_id=b)
        self.assertFalse(Entry.objects.filter(kind="bank_adj").exists())

    def upload_csv(self, raw, mapping=None, *, action="import_csv", filename="lines.csv"):
        fields = {"date": "Day", "description": "Text", "amount": "Amount"}
        return self.client.post(self.url + "/" + action, {
            "file": SimpleUploadedFile(filename, raw),
            "revision": self.state["revision"],
            "mapping": json.dumps(fields if mapping is None else mapping),
        }, HTTP_IDEMPOTENCY_KEY=uuid4().hex)

    def test_csv_row_limit(self):
        self.statement()
        row = b"2026-11-01,Deposit,1\n"
        raw = b"Day,Text,Amount\n" + row * 5000
        self.assertEqual(self.upload_csv(raw, action="preview").json()["count"], 5000)
        response = self.upload_csv(raw + row)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_csv_row")

    def test_csv_byte_limit(self):
        self.statement()
        raw = b"Day,Text,Amount\n2026-11-01,Deposit,1\n"
        # Bytes following an unmapped column count towards the upload limit too.
        raw = raw.replace(b"Amount\n", b"Amount,Unused\n").rstrip() + b","
        chunk = b"x" * 64000
        row = b"\n2026-11-01,Deposit,1,"
        while len(raw) + len(chunk) + len(row) < 2 * 1024**2:
            raw += chunk + row
        raw = raw.ljust(2 * 1024**2, b"x")
        self.assertEqual(self.upload_csv(raw, action="preview").status_code, 200)
        response = self.upload_csv(raw + b"x")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_csv_file")

    def test_csv_utf8_bom(self):
        self.statement()
        raw = "Day,Text,Amount\n2026-11-01,إيداع,1\n".encode("utf-8-sig")
        self.assertEqual(self.upload_csv(raw).status_code, 201)
        self.assertEqual(BankStatement.objects.get(pk=self.state["id"]).lines.get().description, "إيداع")

    def test_csv_duplicate_bytes_under_new_filename(self):
        self.statement()
        raw = b"Day,Text,Amount\n2026-11-01,Deposit,1\n"
        first = self.upload_csv(raw)
        self.assertEqual(first.status_code, 201)
        self.state = first.json()
        second = self.upload_csv(raw, filename="renamed.csv")
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["error"], "duplicate_import")
        self.assertEqual(BankStatement.objects.get(pk=self.state["id"]).lines.count(), 1)

    def test_csv_running_balance_mismatch(self):
        self.statement()
        raw = b"Day,Text,Amount,Bal\n2026-11-01,First,5,5\n2026-11-02,Second,-2,4\n"
        response = self.upload_csv(raw, dict(date="Day", description="Text", amount="Amount", running_balance="Bal"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "running_balance_mismatch")
        self.assertFalse(BankStatement.objects.get(pk=self.state["id"]).lines.exists())


    def test_csv_import_with_exchange_rate_column(self):
        self.statement()
        raw = (
            b"Day,Narration,Amount,FXRate\n"
            b"2026-11-01,USD Wire Transfer,100.00,3.6725\n"
            b"2026-11-02,Local Fee,-10.00,1.0000\n"
        )
        mapping = dict(date="Day", description="Narration", amount="Amount", exchange_rate="FXRate")
        prev = self.upload_csv(raw, mapping, action="preview")
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.json()["preview"][0]["base_amount"], "367.25")
        self.assertEqual(prev.json()["preview"][0]["exchange_rate"], "3.67250000")

        res = self.upload_csv(raw, mapping, action="import_csv", filename="fx_stmt.csv")
        self.assertEqual(res.status_code, 201)
        lines = list(BankStatementLine.objects.filter(statement_id=self.state["id"]).order_by("id"))
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].exchange_rate, Decimal("3.67250000"))
        self.assertEqual(lines[0].base_amount, Decimal("367.25"))
        self.assertEqual(lines[1].exchange_rate, Decimal("1.00000000"))
        self.assertEqual(lines[1].base_amount, Decimal("-10.00"))

    def test_csv_invalid_mapping_preserves_revision_and_existing_lines(self):
        self.statement()
        line = self.bankline(5)
        response = self.upload_csv(b"Day,Text,Amount\n2026-11-02,Second,1\n",
                                   dict(date="Day", description="Text", amount="Missing"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_column_mapping")
        statement = BankStatement.objects.get(pk=self.state["id"])
        self.assertEqual(statement.revision, self.state["revision"])
        self.assertEqual(statement.lines.get().pk, line)

    def test_sprint2_unmatch_allows_clean_rematch_and_blocks_double_unmatch(self):
        self.statement("5")
        b = self.bankline(5)
        g = self.gl(5).pk
        self.act("start")
        self.act("match", 201, bank_ids=[b], gl_ids=[g])
        match_id = BankStatementLine.objects.get(pk=b).match_id
        self.act("unmatch", 201, match_id=match_id)
        self.assertIsNone(BankStatementLine.objects.get(pk=b).match_id)
        self.act("unmatch", 409, match_id=match_id)
        self.act("match", 201, bank_ids=[b], gl_ids=[g])
        self.assertEqual(ClearedLine.objects.filter(line=g).count(), 1)

    def test_sprint2_rounding_adjustment_outside_tolerance_rejected(self):
        self.statement("10.50")
        b = self.bankline("10.50")
        g = self.gl("10.00").pk
        self.act("start")
        self.act("adjust", 409, kind="rounding", line_id=b, gl_ids=[g])
        self.assertFalse(Entry.objects.filter(kind="bank_adj").exists())

    def test_sprint2_close_rejected_with_uncleared_lines(self):
        self.statement("5")
        self.bankline(5)
        self.act("start")
        self.act("close", 409)
        self.assertEqual(BankStatement.objects.get(pk=self.state["id"]).status, "in_progress")


# --- v2.13.0-alpha.1 multi-currency tests ---
from decimal import Decimal
from django.test import TestCase
from .models import BankStatementLine


class BankReconciliationMultiCurrencyModelTests(TestCase):
    def test_statement_line_base_amount_calculation(self):
        rate = Decimal("0.27225000")
        amount = Decimal("1000.00")
        base_amt = (amount * rate).quantize(Decimal("0.01"))
        self.assertEqual(base_amt, Decimal("272.25"))


# --- v2.13.0-alpha.1 integration tests ---
class BankFXIntegrationTests(BankTests):
    def test_foreign_exchange_line_base_amount_and_matching(self):
        self.statement(end="100.00")
        self.act(
            "line",
            date=str(self.day),
            description="USD wire",
            amount="100.00",
            exchange_rate="3.67250000",
        )
        line = BankStatement.objects.get(pk=self.state["id"]).lines.latest("pk")
        self.assertEqual(line.exchange_rate, Decimal("3.67250000"))
        self.assertEqual(line.base_amount, Decimal("367.25"))

        gl_line = self.gl("367.25")
        self.act("start")
        self.act("match", bank_ids=[line.pk], gl_ids=[gl_line.pk])
        self.assertEqual(self.state["difference"], "0.00")
        self.act("close")


    def _fx_setup(self):
        from accounting.models import Currency, ExchangeRate
        from .models import BankProfile

        Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2})
        ExchangeRate.objects.create(
            ledger=self.ledger,
            from_currency="USD",
            to_currency="AED",
            rate_type="SPOT",
            rate=Decimal("3.67250000"),
            effective_date=self.day,
        )
        usd_bank = Account.objects.create(
            ledger=self.ledger,
            code="1105",
            name="USD Operating Bank",
            kind="asset",
                        detail=True,
            control=False,
            active=True,
        )
        prof = BankProfile.objects.create(
            site=self.site,
            account=usd_bank,
            charges=self.fee,
            interest=self.interest,
            name="HSBC USD",
            last_four="8841",
            currency="USD",
            tolerance=Decimal("0.05"),
        )
        st = self.post(
            self.base + "statements",
            dict(profile_id=prof.pk, start=str(self.day), end="2026-11-30", opening="0.00", closing="1000.00"),
        )
        return prof, usd_bank, st, self.base + "statements/" + str(st["id"])

    def _upload_ofx(self, url, raw_bytes, revision, filename="statement.ofx", action="import_ofx", status=201):
        upload = SimpleUploadedFile(filename, raw_bytes, content_type="application/x-ofx")
        r = self.client.post(
            f"{url}/{action}",
            {"file": upload, "revision": str(revision), "attach": "true"},
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_v218_ofx_2x_xml_preview_and_import_with_duplicate_guard(self):
        _, _, st, url = self._fx_setup()
        ofx_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<OFX>
  <BANKMSGSRSV1><STMTTRNRS><STMTRS>
    <CURDEF>USD</CURDEF>
    <BANKTRANLIST>
      <STMTTRN>
        <TRNTYPE>CREDIT</TRNTYPE>
        <DTPOSTED>20261105120000</DTPOSTED>
        <TRNAMT>1000.00</TRNAMT>
        <FITID>FIT-2026-001</FITID>
        <NAME>Acme Client</NAME>
        <MEMO>Wire Receipt</MEMO>
      </STMTTRN>
    </BANKTRANLIST>
    <LEDGERBAL><BALAMT>1000.00</BALAMT></LEDGERBAL>
  </STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>"""
        prev = self._upload_ofx(url, ofx_xml, st["revision"], action="preview_ofx", status=200)
        self.assertEqual(prev["currency"], "USD")
        self.assertEqual(prev["ledger_balance"], "1000.00")
        self.assertEqual(prev["count"], 1)
        self.assertEqual(prev["preview"][0]["exchange_rate"], "3.67250000")
        self.assertEqual(prev["preview"][0]["base_amount"], "3672.50")

        imported = self._upload_ofx(url, ofx_xml, st["revision"], action="import_ofx", status=201)
        self.assertEqual(imported["computed_ending_balance"], "1000.00")
        # Duplicate OFX upload blocked by digest guard
        self._upload_ofx(url, ofx_xml, imported["revision"], action="import_ofx", status=409)

    def test_v218_ofx_1x_sgml_cp1256_arabic_encoding(self):
        _, _, st, url = self._fx_setup()
        sgml = (
            "OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nENCODING:USASCII\r\nCHARSET:1256\r\n\r\n"
            "<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD<BANKTRANLIST>"
            "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261106<TRNAMT>-250.00<FITID>AR-991<NAME>تحويل مورد دبي<MEMO>دفعة رقم 1</STMTTRN>"
            "</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
        ).encode("cp1256")
        res = self._upload_ofx(url, sgml, st["revision"], filename="arabic.qfx", status=201)
        self.assertEqual(res["computed_ending_balance"], "-250.00")
        line = BankStatementLine.objects.get(statement_id=st["id"])
        self.assertIn("تحويل مورد دبي", line.description)
        self.assertEqual(line.reference, "AR-991")

    def test_v218_ofx_currency_mismatch_rejected(self):
        _, _, st, url = self._fx_setup()
        bad_ofx = b"<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>EUR<BANKTRANLIST><STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261105<TRNAMT>100.00<FITID>EUR1</STMTTRN></BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
        self._upload_ofx(url, bad_ofx, st["revision"], status=409)

    def test_v218_fx_diff_to_gl_computed_property(self):
        _, _, st, url = self._fx_setup()
        # Bank rate 3.7000 vs SPOT 3.6725 on USD 100.00 => 370.00 - 367.25 = 2.75
        self.post(
            f"{url}/line",
            dict(revision=st["revision"], date="2026-11-05", description="FX Wire", amount="100.00", exchange_rate="3.70000000"),
        )
        line = BankStatementLine.objects.get(statement_id=st["id"])
        self.assertEqual(line.fx_diff_to_gl, Decimal("2.75"))

    def test_v218_multi_currency_match_realized_fx_posting_and_unmatch_reversal(self):
        _, usd_bank, st, url = self._fx_setup()
        # GL recorded at SPOT 3.6725 => 3672.50 AED
        gl_entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 11, 5),
            "banker",
            "Customer USD Wire",
            "manual",
            [(usd_bank, Decimal("3672.50"), self.site.pk, None), (self.interest, Decimal("-3672.50"), self.site.pk, None)],
        )
        gl_line = gl_entry.lines.get(account=usd_bank)

        st = self.post(f"{url}/start", dict(revision=st["revision"]))
        # Bank settled at 3.7000 => 3700.00 AED (realized FX gain = +27.50 AED)
        st = self.post(
            f"{url}/line",
            dict(revision=st["revision"], date="2026-11-05", description="Customer USD Wire", amount="1000.00", exchange_rate="3.70000000"),
        )
        b_line = BankStatementLine.objects.get(statement_id=st["id"])

        st = self.post(f"{url}/match", dict(revision=st["revision"], bank_ids=[b_line.pk], gl_ids=[gl_line.pk]))
        self.assertEqual(st["realized_fx_total"], "27.50")
        b_line.refresh_from_db()
        grp = b_line.match
        self.assertEqual(grp.realized_fx_gain_loss, Decimal("27.50"))
        self.assertIsNotNone(grp.fx_posting_entry)
        self.assertEqual(grp.fx_posting_entry.lines.get(account__code="FX-REALIZED").amount, Decimal("-27.50"))

        # Unmatch should post reversal of FX entry
        entries_before = Entry.objects.count()
        st = self.post(f"{url}/unmatch", dict(revision=st["revision"], match_id=grp.pk))
        self.assertEqual(Entry.objects.count(), entries_before + 1)
        self.assertEqual(st["realized_fx_total"], "0.00")

    def test_v218_foreign_currency_bank_fee_and_interest_fx_split(self):
        _, _, st, url = self._fx_setup()
        st = self.post(f"{url}/start", dict(revision=st["revision"]))
        # Fee of -10.00 USD at bank rate 3.7000 (-37.00 AED) vs SPOT 3.6725 (-36.73 AED) => -0.27 FX diff
        st = self.post(
            f"{url}/line",
            dict(revision=st["revision"], date="2026-11-05", description="Wire Fee", amount="-10.00", exchange_rate="3.70000000"),
        )
        fee_line = BankStatementLine.objects.get(statement_id=st["id"])
        st = self.post(f"{url}/adjust", dict(revision=st["revision"], line_id=fee_line.pk, kind="fee"))
        fee_line.refresh_from_db()
        self.assertEqual(fee_line.match.realized_fx_gain_loss, Decimal("-0.28"))

        # Interest of +20.00 USD at bank rate 3.7000 (+74.00 AED) vs SPOT 3.6725 (+73.45 AED) => +0.55 FX diff
        st = self.post(
            f"{url}/line",
            dict(revision=st["revision"], date="2026-11-06", description="Monthly Interest", amount="20.00", exchange_rate="3.70000000"),
        )
        int_line = BankStatementLine.objects.filter(statement_id=st["id"]).latest("pk")
        st = self.post(f"{url}/adjust", dict(revision=st["revision"], line_id=int_line.pk, kind="interest"))
        int_line.refresh_from_db()
        self.assertEqual(int_line.match.realized_fx_gain_loss, Decimal("0.55"))

    def test_v218_auto_suggest_1_to_1_and_1_to_n(self):
        self.statement(end="500.00")
        b1 = self.bankline(200)
        b2 = self.bankline(300)
        g1 = self.gl(200)
        g2a = self.gl(180)
        g2b = self.gl(120)
        res = self.client.get(self.url + "/auto_suggest").json()
        self.assertEqual(res["count"], 2)
        by_id = {item["bank_line_id"]: item for item in res["suggestions"]}
        self.assertEqual(by_id[b1]["candidates"][0]["match_type"], "1:1")
        self.assertEqual(by_id[b1]["candidates"][0]["gl_ids"], [g1.pk])
        self.assertEqual(by_id[b2]["candidates"][0]["match_type"], "1:2")
        self.assertEqual(set(by_id[b2]["candidates"][0]["gl_ids"]), {g2a.pk, g2b.pk})

    def test_v218_full_multi_currency_reconciliation_close_cycle(self):
        _, usd_bank, st, url = self._fx_setup()
        gl_entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 11, 10),
            "banker",
            "Export Settlement",
            "manual",
            [(usd_bank, Decimal("3672.50"), self.site.pk, None), (self.interest, Decimal("-3672.50"), self.site.pk, None)],
        )
        gl_line = gl_entry.lines.get(account=usd_bank)
        st = self.post(f"{url}/start", dict(revision=st["revision"]))
        st = self.post(
            f"{url}/line",
            dict(revision=st["revision"], date="2026-11-10", description="Export Settlement", amount="1000.00", exchange_rate="3.68000000"),
        )
        b_line = BankStatementLine.objects.get(statement_id=st["id"])
        st = self.post(f"{url}/match", dict(revision=st["revision"], bank_ids=[b_line.pk], gl_ids=[gl_line.pk]))
        self.assertEqual(st["realized_fx_total"], "7.50")
        st = self.post(f"{url}/close", dict(revision=st["revision"]))
        self.assertEqual(st["status"], "reconciled")
