"""Small invented records used for offline training and tests only."""
from .store import encode, now, put, save_capture


def demo(root):
    base = dict(authority_name="Example Transit Authority", fiscal_year_end_date="2024-12-31",
                vendor_name="Sample Rail Works", contract_amount="100000",
                award_process="Authority Contract - Competitive Bid",
                procurement_description="Track inspections", amount_expended_for_fiscal_year="70000",
                number_of_bids_or_proposals_received="1")
    state = [dict(base, row_id=f"S{i}", transaction_number=f"T{i}") for i in range(3)]
    state[0]["amount_expended_to_date"] = "120000"
    local = [dict(base, row_id="L1", vendor_name="Example Fixture Supply",
                  award_process="Authority Contract - Non-Competitive Bid",
                  amount_expended_for_fiscal_year="$80,000.00", fair_market_value="$60,000.00")]
    city = [dict(agency_name="Sample City Bureau", vendor_name="Example Lighting Co.",
                 start_date=f"2025-01-0{i}", row_id=f"C{i}", pin="EXAMPLE-1",
                 request_id=str(i), contract_amount=str(50000 * i)) for i in (1, 2)]
    sources = {}
    for source, rows in (("state", state), ("local", local), ("nyc", city)):
        raw = encode(rows)
        page = dict(sha256=put(root, raw), count=len(rows), size=len(raw),
                    url="synthetic", retrieved=now())
        sources[source] = dict(name="Synthetic " + source, portal="synthetic",
                               pages=[page], used=len(rows), truncated=False)
    return save_capture(root, "runs", sources, synthetic=True, year=None, limit=None)
