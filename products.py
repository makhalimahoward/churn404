"""Product detail for the Marketing modal: what the product is, the rule that suggests it, and the customers it
suggests with the transactions behind each one. Masked IDs only, never names."""
from urllib.parse import unquote

PRODUCT_INFO = {
    "Savings": {"what": "A place to keep money that earns interest.",
                "rule": "Proposed rule, for staff review. Customers who deposit cash regularly and hold a Fixed Deposit but no savings account."},
    "Current (Gold)": {"what": "A premium everyday account for higher earners.",
                       "rule": "Proposed rule, for staff review. Top-quarter income customers who hold a current account but not Gold."},
    "Fixed Deposit": {"what": "Money locked away for a set period to earn a higher rate.",
                      "rule": "Customers who deposit cash regularly and hold no Fixed Deposit or savings account."},
    "Student": {"what": "An account for students.",
                "rule": "Not scored yet. Needs a student flag or date of birth, which the queue does not have."},
    "Multi-Currency Visa": {"what": "A card for holding and spending several currencies.",
                            "rule": "Customers who buy foreign currency regularly. This is the concept paper's forex rule, mapped to this card. The product team should confirm the mapping."},
    "Visa Travel": {"what": "A card for spending abroad in foreign currency.",
                    "rule": "Not one of the concept paper's product rules, so it is not scored."},
    "Salary-Based Loan": {"what": "A loan repaid from a regular salary.",
                          "rule": "Loans are for staff review only, per the concept paper. No automatic suggestion."},
    "School Fees Loan": {"what": "A loan to pay school fees.",
                         "rule": "Not scored yet. Needs school fee payment history, which the queue does not have."},
    "City Hopper": {"what": "The product definition has not been confirmed yet.",
                    "rule": "Not scored yet. Needs the product definition from the product team."},
    "Receiving remittances": {"what": "Money sent home by family abroad.",
                              "rule": "Not a product suggestion. Counted from RM feedback notes that mention remittances or family abroad."},
}


def _num(x):
    """A number from the queue, or None when the column is missing (the pipeline has not been rerun yet)."""
    if x in (None, ""):
        return None
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def product_detail(name, rows, limit=20):
    name = unquote(name)
    info = PRODUCT_INFO.get(name)
    if info is None:
        return None
    hits = [r for r in rows if r.get("product_suggestion") == name and r.get("type") in ("save", "grow")]
    hits.sort(key=lambda r: -(_num(r.get("value_score")) or 0))
    sample = [{
        "masked_id": r["masked_id"],
        "branch": r.get("home_branch", ""),
        "reason": r.get("why_product", ""),
        "cash_deposits": _num(r.get("cash_deposits_window")),
        "card_spends": _num(r.get("card_spends_window")),
        "forex_buys": _num(r.get("forex_buys_window")),
        "income_usd_pm": _num(r.get("estimated_monthly_income_usd")),
        "value_score": _num(r.get("value_score")),
    } for r in hits[:limit]]
    return {"product": name, "what": info["what"], "rule": info["rule"], "count": len(hits), "sample": sample}