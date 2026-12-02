import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from backbone.http import Problem


def decode_ofx(raw: bytes) -> str:
    if not raw or len(raw) > 2 * 1024 * 1024:
        raise Problem("invalid_ofx_file", field="file")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            raise Problem("invalid_ofx_encoding", field="file") from None

    header_probe = raw[:1024].decode("ascii", errors="ignore").upper()
    preferred = []
    if "CHARSET:1256" in header_probe or "ENCODING:WINDOWS-1256" in header_probe:
        preferred = ["cp1256", "utf-8", "iso-8859-1"]
    elif "CHARSET:1252" in header_probe or "ISO-8859-1" in header_probe:
        preferred = ["iso-8859-1", "utf-8", "cp1256"]
    else:
        preferred = ["utf-8", "cp1256", "iso-8859-1"]

    for enc in preferred:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise Problem("invalid_ofx_encoding", field="file")


def _parse_ofx_date(raw_val: str) -> str:
    cleaned = re.sub(r"\[.*?\]", "", (raw_val or "").strip())
    digits = re.match(r"^(\d{8})", cleaned)
    if not digits:
        raise Problem("invalid_ofx_date", field="date")
    token = digits.group(1)
    try:
        parsed = datetime.strptime(token, "%Y%m%d").date()
        return parsed.isoformat()
    except ValueError:
        raise Problem("invalid_ofx_date", field="date") from None


def _parse_ofx_amount(raw_val: str) -> Decimal:
    cleaned = (raw_val or "").strip().replace(",", "")
    try:
        val = Decimal(cleaned).quantize(Decimal("0.01"))
        if not val.is_finite() or abs(val) >= 10**18:
            raise ValueError()
        return val
    except (InvalidOperation, ValueError):
        raise Problem("invalid_ofx_amount", field="amount") from None


def _extract_sgml_tag(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}>([^<\r\n]+)", block, flags=re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _parse_xml_ofx(body: str):
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise Problem("invalid_ofx_xml") from exc

    curdef = ""
    for elem in root.iter():
        if elem.tag.split("}")[-1].upper() == "CURDEF" and elem.text:
            curdef = elem.text.strip().upper()
            break

    ledger_bal = None
    for elem in root.iter():
        if elem.tag.split("}")[-1].upper() == "LEDGERBAL":
            for child in elem:
                if child.tag.split("}")[-1].upper() == "BALAMT" and child.text:
                    ledger_bal = _parse_ofx_amount(child.text)
                    break

    txns = []
    for elem in root.iter():
        if elem.tag.split("}")[-1].upper() == "STMTTRN":
            fields = {}
            for child in elem:
                tag = child.tag.split("}")[-1].upper()
                fields[tag] = (child.text or "").strip()
            txns.append(fields)
    return curdef, ledger_bal, txns


def _parse_sgml_ofx(body: str):
    curdef = _extract_sgml_tag(body, "CURDEF").upper()
    bal_block = re.search(r"<LEDGERBAL>(.*?)(?:</LEDGERBAL>|(?=<AVAILBAL>|</STMTRS>|</CCSTMTRS>))", body, flags=re.IGNORECASE | re.DOTALL)
    ledger_bal = None
    if bal_block:
        balamt = _extract_sgml_tag(bal_block.group(1), "BALAMT")
        if balamt:
            ledger_bal = _parse_ofx_amount(balamt)

    blocks = re.findall(
        r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>|</BANKTRANLIST>))",
        body,
        flags=re.IGNORECASE | re.DOTALL,
    )
    txns = []
    for blk in blocks:
        txns.append(
            {
                "TRNTYPE": _extract_sgml_tag(blk, "TRNTYPE").upper(),
                "DTPOSTED": _extract_sgml_tag(blk, "DTPOSTED"),
                "TRNAMT": _extract_sgml_tag(blk, "TRNAMT"),
                "FITID": _extract_sgml_tag(blk, "FITID"),
                "CHECKNUM": _extract_sgml_tag(blk, "CHECKNUM"),
                "REFNUM": _extract_sgml_tag(blk, "REFNUM"),
                "NAME": _extract_sgml_tag(blk, "NAME"),
                "MEMO": _extract_sgml_tag(blk, "MEMO"),
            }
        )
    return curdef, ledger_bal, txns


def parse_ofx_bytes(raw: bytes, statement):
    from accounting.models import ExchangeRate

    text = decode_ofx(raw)
    ofx_start = re.search(r"<OFX\b", text, flags=re.IGNORECASE)
    if not ofx_start:
        raise Problem("invalid_ofx_format", field="file")
    body = text[ofx_start.start():].strip()

    is_xml = text[:ofx_start.start()].lstrip().startswith("<?xml") or "</TRNAMT>" in body.upper()
    if is_xml:
        curdef, ledger_bal, raw_txns = _parse_xml_ofx(body)
    else:
        curdef, ledger_bal, raw_txns = _parse_sgml_ofx(body)

    profile_currency = (statement.profile.currency or "").upper()
    if curdef and profile_currency and curdef != profile_currency:
        raise Problem("ofx_currency_mismatch", 409, field="currency")

    if not raw_txns:
        raise Problem("empty_ofx", field="file")
    if len(raw_txns) > 5000:
        raise Problem("ofx_too_many_rows", field="file")

    ledger = statement.profile.account.ledger
    base_currency = (ledger.currency or "").upper()
    rows = []
    for idx, item in enumerate(raw_txns, 1):
        dt_iso = _parse_ofx_date(item.get("DTPOSTED", ""))
        amt = _parse_ofx_amount(item.get("TRNAMT", ""))
        if amt == Decimal("0.00"):
            continue
        name = item.get("NAME", "")
        memo = item.get("MEMO", "")
        trntype = item.get("TRNTYPE", "")
        desc_parts = [p for p in (name, memo) if p]
        description = " - ".join(desc_parts) if desc_parts else (trntype or f"OFX Transaction {idx}")
        description = description[:300]
        reference = (item.get("FITID") or item.get("REFNUM") or item.get("CHECKNUM") or "")[:150]

        rate = Decimal("1.00000000")
        if profile_currency and base_currency and profile_currency != base_currency:
            spot = (
                ExchangeRate.objects.filter(
                    ledger=ledger,
                    from_currency=profile_currency,
                    to_currency=base_currency,
                    rate_type="SPOT",
                    effective_date__lte=date.fromisoformat(dt_iso),
                )
                .order_by("-effective_date", "-id")
                .values_list("rate", flat=True)
                .first()
            )
            if spot:
                rate = Decimal(str(spot)).quantize(Decimal("0.00000001"))

        rows.append(
            {
                "date": dt_iso,
                "description": description,
                "reference": reference,
                "amount": amt,
                "exchange_rate": rate,
                "trntype": trntype,
            }
        )

    if not rows:
        raise Problem("empty_ofx", field="file")

    # Sort chronologically so prepare_lines sequential date check succeeds cleanly
    rows.sort(key=lambda r: r["date"])
    return {
        "currency": curdef or profile_currency,
        "ledger_balance": format(ledger_bal, ".2f") if ledger_bal is not None else None,
        "rows": rows,
    }
