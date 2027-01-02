"""The instrument types the tracker includes at launch, each with its own fields.

Every row also has the common columns on `HubOffer` (name, series, tranche,
opening and closing dates, source link, date checked, status). The fields
below live in `HubOffer.fields`.

Rules that matter here:
- Coupon, yield, discount rate, profit (or rental) rate, fund returns and
  distributions are separate fields with their own labels. A profit rate is
  never labelled as a yield.
- A missing figure is simply absent. Cards and offer details leave it out
  (no empty box); nothing is ever estimated.
- `public_summary` is the only free text written for the public card.
  `HubOffer.notes` stays private (admin only): it holds collection details.
- A fund with a closing date is an offer (time-limited): it counts as open
  until that date. A fund without one shows its latest data.
- Private deals are not an instrument type, so they cannot be added: they
  have no public source against which their facts can be checked.
"""

import re
from dataclasses import asdict, dataclass

# Field value types
TEXT = "text"
LONGTEXT = "longtext"
DATE = "date"
PERCENT = "percent"  # % a year (or % for the stated period), stored as a decimal string
DECIMAL = "decimal"  # a price in naira, stored as a decimal string
MONEY = "money"  # whole naira, stored as an integer (the full number)
INT = "int"
URL = "url"
CHOICE = "choice"
BOOL = "bool"
RATINGS = "ratings"  # list of {agency, grade, expiry, belongs_to}
NAMES = "names"  # list of names as published
SOURCES = "sources"  # {field key: {url, as_of}}: where each figure was published, and when

RATING_OWNERS = {"issuer": "Issuer's rating", "parent": "Parent's rating", "originator": "Originator's rating"}

# Rate kinds, for exports and the "rate type" column. Kept apart on purpose.
RATE_YIELD = "Yield"
RATE_DISCOUNT = "Discount rate"
RATE_PROFIT = "Profit rate"
RATE_COUPON = "Coupon"
RATE_RETURN = "Fund return"
RATE_DISTRIBUTION = "Distribution yield"

# What kind of row a type is. Only "offer" rows are time-limited and need a
# closing date; the others show the date of their latest data instead.
KIND_OFFER = "offer"
KIND_AUCTION = "auction_result"
KIND_FUND = "fund"
KIND_LISTED = "listed"
KIND_LINK = "link"

LISTING_VENUES = ["NGX", "FMDQ", "NGX and FMDQ", "Not listed"]
PAYMENT_FREQUENCIES = ["Monthly", "Quarterly", "Semi-annually", "Annually", "At maturity"]

TENOR_BANDS = {
    "up_to_90": ("Up to 90 days", 0, 90),
    "91_180": ("91 to 180 days", 91, 180),
    "181_270": ("181 to 270 days", 181, 270),
    "271_364": ("271 to 364 days", 271, 364),
    "1_3_years": ("1 to 3 years", 365, 1095),
    "over_3_years": ("Over 3 years", 1096, 10**6),
}
# The sign-up form's "preferred tenor" uses the short bands only (guide).
PREFERRED_TENOR_BANDS = ["up_to_90", "91_180", "181_270", "271_364"]


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    type: str
    choices: tuple = ()
    rate: str | None = None  # which rate kind this is, if it is a rate
    optional_note: str | None = None
    max_length: int | None = None  # text fields only; overrides the type's default limit


@dataclass(frozen=True)
class InstrumentType:
    key: str
    label: str
    plural: str
    kind: str
    name_label: str
    fields: tuple[Field, ...]
    series_label: str | None = "Series"
    tranche_label: str | None = "Tranche"
    # Bond-like types can be a primary offer (time-limited) or a listed
    # instrument (no closing date; shows its latest price date).
    can_be_listed: bool = False
    # Which field dates the latest data, for rows that are not time-limited.
    data_date_fields: tuple[str, ...] = ()
    # Normal update period in days; older than this and the row is flagged
    # out of date. None for time-limited offers.
    stale_after_days: int | None = None
    # The fields that, with the name, identify a row for duplicate checks.
    identity_fields: tuple[str, ...] = ("series", "tranche")
    # (yield field, discount field, tenor-in-days field) for the yield check,
    # only where that formula fits.
    yield_check: tuple[str, str, str] | None = None
    description: str = ""

    def spec(self) -> dict:
        d = asdict(self)
        d["fields"] = [asdict(f) for f in self.fields]
        return d


def _f(key, label, type_, **kw) -> Field:
    if "choices" in kw:
        kw["choices"] = tuple(kw["choices"])
    return Field(key, label, type_, **kw)


RATINGS_FIELD = _f("ratings", "Rating", RATINGS)
OFFER_SIZE = _f("offer_size_ngn", "Offer size (₦)", MONEY)
MINIMUM = _f("minimum_subscription_ngn", "Minimum subscription (₦)", MONEY)
MATURITY = _f("maturity_date", "Maturity date", DATE)
PAY_FREQ = _f("payment_frequency", "Payment frequency", CHOICE, choices=PAYMENT_FREQUENCIES)
LISTING = _f("listing_venue", "Listing venue", CHOICE, choices=LISTING_VENUES)
SECURITY = _f("security_or_guarantee", "Security or guarantee (as published)", LONGTEXT)
LATEST_PRICE = _f("latest_price_ngn", "Latest published price (₦)", DECIMAL)
LATEST_YIELD = _f("latest_yield_pct", "Latest published yield (% a year)", PERCENT, rate=RATE_YIELD)
LATEST_PRICE_DATE = _f("latest_price_date", "Date of latest price or yield", DATE)
IS_LISTED = _f("is_listed", "Listed instrument (not a primary offer)", BOOL)
# Shown on the public card. Never copied from the private admin notes.
PUBLIC_SUMMARY = _f("public_summary", "Summary", LONGTEXT, max_length=400,
                    optional_note="Public: shown on the card. One or two plain sentences. Private notes are never shown.")


COMMERCIAL_PAPER = InstrumentType(
    key="commercial_paper", label="Commercial paper", plural="Commercial paper", kind=KIND_OFFER,
    name_label="Issuer",
    description="Short-term company debt, usually sold at a discount and repaid in under a year.",
    fields=(
        RATINGS_FIELD,
        _f("yield_pct", "Yield (% a year)", PERCENT, rate=RATE_YIELD),
        _f("discount_rate_pct", "Discount rate (% a year)", PERCENT, rate=RATE_DISCOUNT),
        _f("is_non_interest", "Non-interest offer", BOOL),
        _f("profit_rate_pct", "Profit rate (% a year)", PERCENT, rate=RATE_PROFIT,
           optional_note="Non-interest offers only. Never labelled as a yield."),
        _f("tenor_days", "Tenor (days)", INT),
        OFFER_SIZE, MINIMUM,
        _f("arrangers", "Arrangers and dealers", NAMES),
        PUBLIC_SUMMARY,
    ),
    yield_check=("yield_pct", "discount_rate_pct", "tenor_days"),
)

TREASURY_BILL = InstrumentType(
    key="treasury_bill", label="Treasury bill", plural="Treasury bills", kind=KIND_AUCTION,
    name_label="Issuer", series_label=None, tranche_label=None,
    description="Federal Government short-term bills sold at the primary auction.",
    fields=(
        _f("auction_date", "Auction date", DATE),
        _f("tenor_days", "Tenor (days)", CHOICE, choices=[91, 182, 364]),
        MATURITY,
        _f("amount_offered_ngn", "Amount offered (₦)", MONEY),
        _f("amount_subscribed_ngn", "Amount subscribed (₦)", MONEY),
        _f("amount_allotted_ngn", "Amount allotted (₦)", MONEY),
        _f("stop_rate_pct", "Stop rate (discount rate, % a year)", PERCENT, rate=RATE_DISCOUNT),
        _f("true_yield_pct", "True yield (% a year)", PERCENT, rate=RATE_YIELD),
        _f("bid_range", "Bid range (as published)", TEXT),
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("auction_date",), stale_after_days=14,
    identity_fields=("auction_date", "tenor_days"),
    yield_check=("true_yield_pct", "stop_rate_pct", "tenor_days"),
)

FGN_BOND = InstrumentType(
    key="fgn_bond", label="FGN bond", plural="FGN bonds", kind=KIND_AUCTION,
    name_label="Issuer", series_label="Series or bond code", tranche_label=None,
    description="Federal Government bonds sold at the monthly auction.",
    fields=(
        _f("auction_date", "Auction date", DATE),
        _f("coupon_pct", "Coupon (% a year)", PERCENT, rate=RATE_COUPON),
        _f("tenor", "Tenor (as published)", TEXT),
        MATURITY,
        _f("amount_offered_ngn", "Amount offered (₦)", MONEY),
        _f("amount_subscribed_ngn", "Amount subscribed (₦)", MONEY),
        _f("amount_allotted_ngn", "Amount allotted (₦)", MONEY),
        _f("marginal_rate_pct", "Marginal rate (% a year)", PERCENT, rate=RATE_YIELD),
        LATEST_PRICE, LATEST_YIELD, LATEST_PRICE_DATE,
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("latest_price_date", "auction_date"), stale_after_days=35,
    identity_fields=("auction_date", "series"),
)

FGN_SAVINGS_BOND = InstrumentType(
    key="fgn_savings_bond", label="FGN Savings Bond", plural="FGN Savings Bonds", kind=KIND_OFFER,
    name_label="Issuer", series_label=None, tranche_label=None,
    description="Federal Government savings bonds offered to the public each month.",
    fields=(
        _f("offer_month", "Offer month", TEXT),
        _f("tenor_years", "Tenor (years)", CHOICE, choices=[2, 3]),
        _f("coupon_pct", "Coupon (% a year)", PERCENT, rate=RATE_COUPON),
        _f("settlement_date", "Settlement date", DATE),
        MINIMUM,
        _f("maximum_subscription_ngn", "Maximum subscription (₦)", MONEY),
        _f("coupon_payment_dates", "Coupon payment dates", TEXT),
        _f("allotment_result", "Allotment result", LONGTEXT),
        PUBLIC_SUMMARY,
    ),
    identity_fields=("offer_month", "tenor_years"),
)

SUKUK = InstrumentType(
    key="sukuk", label="Sukuk", plural="Sukuk", kind=KIND_OFFER, can_be_listed=True,
    name_label="Issuer",
    description="Non-interest certificates that pay a profit or rental rate.",
    fields=(
        IS_LISTED,
        _f("sukuk_structure", "Sukuk structure (for example Ijarah)", TEXT),
        _f("profit_rate_pct", "Profit or rental rate (% a year)", PERCENT, rate=RATE_PROFIT,
           optional_note="Never labelled as a yield."),
        PAY_FREQ,
        _f("tenor", "Tenor (as published)", TEXT),
        MATURITY, OFFER_SIZE, MINIMUM, RATINGS_FIELD,
        _f("arrangers", "Arranging banks or issuing houses", NAMES),
        LATEST_PRICE, LATEST_PRICE_DATE,
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("latest_price_date",), stale_after_days=7,
)

GREEN_BOND = InstrumentType(
    key="green_bond", label="Green bond", plural="Green bonds", kind=KIND_OFFER, can_be_listed=True,
    name_label="Issuer",
    description="Bonds whose proceeds are stated to fund environmental projects.",
    fields=(
        IS_LISTED,
        _f("coupon_pct", "Coupon (% a year)", PERCENT, rate=RATE_COUPON),
        _f("profit_rate_pct", "Profit rate (% a year)", PERCENT, rate=RATE_PROFIT,
           optional_note="Non-interest green sukuk only. Never labelled as a yield."),
        _f("use_of_proceeds", "Use of proceeds (as stated)", LONGTEXT),
        _f("external_review", "External review or certification", TEXT),
        PAY_FREQ, MATURITY, OFFER_SIZE, MINIMUM, RATINGS_FIELD, LISTING,
        LATEST_PRICE, LATEST_YIELD, LATEST_PRICE_DATE,
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("latest_price_date",), stale_after_days=7,
)

CORPORATE_BOND = InstrumentType(
    key="corporate_bond", label="Corporate bond", plural="Corporate bonds", kind=KIND_OFFER, can_be_listed=True,
    name_label="Issuer",
    description="Longer-term company debt, offered to investors and often listed.",
    fields=(
        IS_LISTED,
        _f("coupon_pct", "Coupon (% a year)", PERCENT, rate=RATE_COUPON),
        PAY_FREQ,
        _f("rate_basis", "Fixed or floating", CHOICE, choices=["Fixed", "Floating"]),
        SECURITY, RATINGS_FIELD, MATURITY, OFFER_SIZE, MINIMUM, LISTING,
        LATEST_PRICE, LATEST_YIELD, LATEST_PRICE_DATE,
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("latest_price_date",), stale_after_days=7,
)

STATE_BOND = InstrumentType(
    key="state_bond", label="State bond", plural="State bonds", kind=KIND_OFFER, can_be_listed=True,
    name_label="Issuing state", tranche_label=None,
    description="Bonds issued by Nigerian state governments.",
    fields=(
        IS_LISTED,
        _f("coupon_pct", "Coupon (% a year)", PERCENT, rate=RATE_COUPON),
        PAY_FREQ, SECURITY, RATINGS_FIELD, MATURITY, OFFER_SIZE, MINIMUM, LISTING,
        LATEST_PRICE, LATEST_YIELD, LATEST_PRICE_DATE,
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("latest_price_date",), stale_after_days=7,
    identity_fields=("series",),
)

FUND = InstrumentType(
    key="fund", label="Money market or mutual fund", plural="Money market and mutual funds", kind=KIND_FUND,
    name_label="Fund name", series_label=None, tranche_label=None,
    description="Collective investment schemes that report a net asset value.",
    fields=(
        _f("fund_manager", "Fund manager", TEXT),
        _f("manager_url", "Fund manager's website", URL,
           optional_note="The manager's own site, linked from How to buy. No tracking or referral codes."),
        _f("fund_type", "Fund type", TEXT),
        _f("nav_ngn", "Net asset value (₦)", MONEY),
        _f("unit_price_ngn", "Unit price (₦)", DECIMAL),
        _f("published_return_pct", "Published yield or return (%)", PERCENT, rate=RATE_RETURN),
        _f("return_period", "Period the yield or return covers", TEXT),
        _f("valuation_date", "Valuation date", DATE),
        _f("sec_nav_report_url", "SEC weekly net asset value report for that week", URL),
        MINIMUM,
        _f("fees", "Fees (where published)", LONGTEXT),
        _f("redemption_terms", "Redemption terms (where published)", LONGTEXT),
        _f("minimum_additional_ngn", "Minimum additional investment (₦)", MONEY),
        RATINGS_FIELD,
        _f("tenor_years", "Tenor (years)", INT,
           optional_note="Closed-ended funds only. Money market funds have no tenor."),
        _f("maximum_offer_size_ngn", "Maximum offer size (₦)", MONEY,
           optional_note="For a fund offer: the most it will raise (\"up to\")."),
        _f("target_return", "Target return (as stated)", TEXT,
           optional_note="A target, not a published yield. For example: 300 to 500 bps over the FGN 10-year bond."),
        _f("field_sources", "Sources for these figures", SOURCES,
           optional_note="Set by the factsheet import: the document each figure comes from and its date."),
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("valuation_date",), stale_after_days=8,
    identity_fields=(),
)

REIT = InstrumentType(
    key="reit", label="REIT", plural="REITs", kind=KIND_LISTED,
    name_label="REIT name", series_label=None, tranche_label=None,
    description="Listed real estate investment trusts.",
    fields=(
        _f("manager", "Manager", TEXT),
        _f("exchange", "Exchange", TEXT),
        _f("ticker", "Ticker", TEXT),
        _f("closing_price_ngn", "Latest closing price (₦)", DECIMAL),
        _f("price_date", "Price date", DATE),
        _f("nav_per_unit_ngn", "Net asset value per unit (₦)", DECIMAL),
        _f("nav_date", "Net asset value date", DATE),
        _f("latest_distribution_ngn", "Latest distribution per unit (₦)", DECIMAL),
        _f("distribution_date", "Distribution date", DATE),
        _f("distribution_yield_pct", "Latest distribution yield (%, if published)", PERCENT, rate=RATE_DISTRIBUTION),
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("price_date", "nav_date"), stale_after_days=7,
    identity_fields=("ticker",),
)

CROWDFUNDING = InstrumentType(
    key="crowdfunding", label="Crowdfunding intermediary", plural="Crowdfunding intermediaries", kind=KIND_LINK,
    name_label="SEC-registered intermediary name", series_label=None, tranche_label=None,
    description="Links to the own portals of SEC-registered crowdfunding intermediaries.",
    fields=(
        _f("sec_register_url", "Entry on the SEC register", URL),
        _f("registration_checked_on", "Date registration was checked", DATE),
        _f("portal_url", "Intermediary's own portal", URL),
        _f("campaign_name", "Campaign on that portal (name only)", TEXT),
        PUBLIC_SUMMARY,
    ),
    data_date_fields=("registration_checked_on",), stale_after_days=90,
    identity_fields=("campaign_name",),
)

TYPES: dict[str, InstrumentType] = {
    t.key: t
    for t in (
        COMMERCIAL_PAPER, TREASURY_BILL, FGN_BOND, FGN_SAVINGS_BOND, SUKUK, GREEN_BOND,
        CORPORATE_BOND, STATE_BOND, FUND, REIT, CROWDFUNDING,
    )
}


def get_type(key: str) -> InstrumentType | None:
    return TYPES.get(key)


def field_map(itype: InstrumentType) -> dict[str, Field]:
    return {f.key: f for f in itype.fields}


def is_time_limited(itype: InstrumentType, fields: dict, closing_date=None) -> bool:
    """A time-limited offer needs a closing date and moves to the archive
    after it. Bond-like rows flagged as listed are not time-limited. A fund
    is time-limited only when it has a closing date (a fund offer, such as a
    closed-ended fund's subscription period)."""
    if itype.kind == KIND_FUND:
        return closing_date is not None
    if itype.kind != KIND_OFFER:
        return False
    if itype.can_be_listed and fields.get("is_listed"):
        return False
    return True


MONEY_MARKET = re.compile(r"money\s*market", re.I)
_CIS = re.compile(r"\s*\bcollective investment scheme\b\s*", re.I)


def is_money_market_fund(instrument_type: str, fields: dict) -> bool:
    return instrument_type == FUND.key and bool(MONEY_MARKET.search(str((fields or {}).get("fund_type") or "")))


def type_label(itype: InstrumentType, fields: dict) -> str:
    """The label a row shows: a fund uses its own fund type (shortened, for
    example "Infrastructure fund (closed-ended)"); otherwise the type's label."""
    if itype.kind == KIND_FUND:
        text = str((fields or {}).get("fund_type") or "").strip()
        if text:
            text = _CIS.sub(" ", text)
            text = re.sub(r"\(\s*\)", "", text)
            text = re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", text))
            text = re.sub(r"\s{2,}", " ", text).strip()
            if text:
                return text[0].upper() + text[1:]
    return itype.label


def schema() -> list[dict]:
    return [t.spec() for t in TYPES.values()]
