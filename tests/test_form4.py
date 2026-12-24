"""All names and numbers here are made up."""
import pytest

from desk.fetch import form4

CIK = 320193


def txn(code="S", ad="D", shares="1000", price: str | None = "50.25", held="9000", day="2026-11-19", derivative=False,
        title="Common Stock"):
    kind = "derivativeTransaction" if derivative else "nonDerivativeTransaction"
    price_xml = f"<value>{price}</value>" if price is not None else '<footnoteId id="F1"/>'
    return f"""<{kind}>
      <securityTitle><value>{title}</value></securityTitle>
      <transactionDate><value>{day}</value></transactionDate>
      <transactionCoding><transactionFormType>4</transactionFormType><transactionCode>{code}</transactionCode>
      </transactionCoding>
      <transactionAmounts>
        <transactionShares><value>{shares}</value></transactionShares>
        <transactionPricePerShare>{price_xml}</transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>{ad}</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts><sharesOwnedFollowingTransaction><value>{held}</value>
      </sharesOwnedFollowingTransaction></postTransactionAmounts>
      <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
    </{kind}>"""


def owner(name="Example Jane", rel="<isOfficer>1</isOfficer><officerTitle>Chief Example Officer</officerTitle>"):
    return (f"<reportingOwner><reportingOwnerId><rptOwnerName>{name}</rptOwnerName></reportingOwnerId>"
            f"<reportingOwnerRelationship>{rel}</reportingOwnerRelationship></reportingOwner>")


def doc(*txns, derivatives=(), owners=None, cik="0000320193") -> str:
    return (f'<?xml version="1.0"?><ownershipDocument><issuer><issuerCik>{cik}</issuerCik></issuer>'
            f"{owners or owner()}<nonDerivativeTable>{''.join(txns)}</nonDerivativeTable>"
            f"<derivativeTable>{''.join(derivatives)}</derivativeTable></ownershipDocument>")


def parse(*args, **kwargs):
    return form4.parse(doc(*args, **kwargs).encode(), CIK)


def test_parses_a_sale():
    result = parse(txn())
    assert result["insiders"] == [{"name": "Example Jane", "role": "Chief Example Officer"}]
    assert result["transactions"] == [{
        "date": "2026-11-19", "code": "S", "code_meaning": "open-market or private sale",
        "category": "open_market_sell", "direction": "disposed", "security": "Common Stock", "derivative": False,
        "shares": 1000.0, "price": 50.25, "value": 50250.0, "shares_held_after": 9000.0, "ownership": "direct"}]


@pytest.mark.parametrize("code, ad, category", [
    ("P", "A", "open_market_buy"), ("S", "D", "open_market_sell"), ("A", "A", "grant"),
    ("M", "A", "option_exercise"), ("F", "D", "tax_withholding"), ("G", "D", "other"), ("?", "D", "other"),
    ("P", "D", "other"), ("S", "", "other"),  # code and acquired/disposed flag disagree
])
def test_categories(code, ad, category):
    assert parse(txn(code, ad))["transactions"][0]["category"] == category


def test_derivative_purchase_is_not_a_share_purchase():
    t = parse(derivatives=[txn("P", "A", derivative=True, title="Put Option")])["transactions"][0]
    assert (t["category"], t["derivative"]) == ("other", True)


def test_missing_numbers_are_none_not_zero():
    t = parse(txn(price=None, shares="lots", held="NaN", day="soon"))["transactions"][0]
    assert [t[k] for k in ("price", "shares", "shares_held_after", "value", "date")] == [None] * 5


def test_reported_zero_price_is_kept_but_gets_no_value():
    t = parse(txn("A", "A", price="0"))["transactions"][0]
    assert t["price"] == 0 and t["value"] is None


def test_date_with_timezone():
    assert parse(txn(day="2026-11-19-05:00"))["transactions"][0]["date"] == "2026-11-19"


def test_joint_filers_and_roles():
    owners = (owner("Fund LP", "<isTenPercentOwner>true</isTenPercentOwner><isDirector>0</isDirector>")
              + owner("Example Joe", "<isDirector>1</isDirector><isOfficer>1</isOfficer>") + owner("No Role", ""))
    assert parse(txn(), owners=owners)["insiders"] == [
        {"name": "Fund LP", "role": "10% owner"}, {"name": "Example Joe", "role": "Officer, Director"},
        {"name": "No Role", "role": None}]


@pytest.mark.parametrize("xml", [
    "", "<html><body>not a form", "<html/>", doc(txn(), cik="999"), doc(txn(), cik=""),
    doc(txn(), owners="<reportingOwner/>"),
    '<!DOCTYPE x [<!ENTITY a "b">]>' + doc(txn()).split("?>", 1)[1],
])
def test_unusable_documents_raise(xml):
    with pytest.raises(form4.Form4Error):
        form4.parse(xml.encode(), CIK)
