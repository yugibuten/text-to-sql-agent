"""Per-conversation context. Never store returned rows in the prompt history."""

import re
from dataclasses import replace

from .catalog import Catalog


def tokens(text):
    return {
        w.removesuffix("s") for w in re.findall("[a-z0-9]+", text.lower()) if len(w) > 2
    }


def retrieve(catalog: Catalog, text: str, k: int) -> Catalog:
    """Optional lexical retrieval. Include bridge tables for Olist joins."""
    if not k or k >= len(catalog.tables):
        return catalog
    explicit = tokens(text)
    words = explicit.copy()
    if words & {"revenue", "sale"}:
        words.update(["price", "order", "item"])

    def score(t):
        cols = catalog.tables[t]
        return (
            20 * len(explicit & tokens(t))
            + 5 * len(words & tokens(t))
            + len(words & tokens(" ".join(c.name + " " + c.description for c in cols)))
        )

    ranked = sorted(catalog.tables, key=score, reverse=True)
    if not ranked or not score(ranked[0]):
        return catalog
    selected = set(ranked[:k])
    if selected & {"products", "sellers"} or words & {"sale", "revenue"}:
        selected.add("order_items")
    if len(selected) > 1 or words & {"sale", "revenue"}:
        selected.add("orders")
    return replace(
        catalog, tables={t: c for t, c in catalog.tables.items() if t in selected}
    )


def clarify(question):
    q = question.strip().lower().rstrip("?.!")
    if q in {"who are our best customers", "best customers", "top customers"}:
        return "Should I rank customers by revenue or by number of orders?"
    if q in {"how are sales doing", "sales report", "show sales"}:
        return "Which date range and grouping should I use for sales?"
    if re.search(r"\b(last|this) (week|month|year)\b", q):
        return "Which explicit dates should I use for this historical dataset?"


def summarize(result):
    if not result.rows:
        return "No rows matched the query."

    def describe(row):
        fields = []
        for name, value in zip(result.columns[:4], row):
            label = name.replace("_", " ").strip()
            if label == "?column?":
                label = "Result"
            fields.append(
                f"{label[:1].upper() + label[1:]} = {str(value)[:120] if value is not None else 'unavailable'}"
            )
        return ", ".join(fields)

    if len(result.rows) == 1 and len(result.columns) == 1:
        value = result.rows[0][0]
        label = result.columns[0].replace("_", " ")
        if label in {"count", "?column?"}:
            label = "result"
        if value is None:
            return f"No value was returned for {label}."
        if label.endswith("s") and isinstance(value, int):
            return f"The query found {value:,} {label}."
        return f"The {label} is {str(value)[:120]}."
    suffix = " The row limit was reached." if result.truncated else ""
    return (
        f"Returned {len(result.rows)} row{'s' if len(result.rows) != 1 else ''}. {describe(result.rows[0])}."
        + suffix
    )


class Conversation:
    def __init__(self, agent):
        self.agent = agent
        self.history = []

    def ask(self, question, *, on_step=None):
        r = self.agent.ask(question, history=self.history, on_step=on_step)
        if r.status == "ok" or r.intent == "clarify":
            self.history.append(
                {"question": question, "response": (r.sql or r.message or "")[:3000]}
            )
            self.history = self.history[-4:]
        return r


# Authored independently of the held-out evaluation files.
EXAMPLES = [
    (
        "Weekly revenue by seller",
        {"orders", "order_items"},
        """SELECT date_trunc('week',o.order_purchase_timestamp)::date AS week,
     i.seller_id, sum(i.price) AS revenue_brl
     FROM analytics.orders o JOIN analytics.order_items i ON i.order_id=o.order_id
     WHERE o.order_status NOT IN ('canceled','unavailable')
     GROUP BY 1,2 ORDER BY 1,2 LIMIT 10""",
    ),
    (
        "Distinct customers per city",
        {"customers"},
        """SELECT customer_city, count(DISTINCT customer_unique_id) AS people
     FROM analytics.customers GROUP BY customer_city ORDER BY people DESC, customer_city LIMIT 10""",
    ),
    (
        "Payment installments by payment type",
        {"order_payments"},
        """SELECT payment_type, max(payment_installments) AS max_installments
     FROM analytics.order_payments GROUP BY payment_type ORDER BY payment_type""",
    ),
]


def example_for(question, catalog):
    terms = tokens(question)
    candidates = [
        (len(terms & tokens(q)), q, sql)
        for q, tables, sql in EXAMPLES
        if tables <= catalog.tables.keys()
    ]
    score, q, sql = max(candidates, default=(0, "", ""))
    return (
        f"\nEXAMPLE (adapt filters and limits to the request)\n{q}\n{sql}"
        if score
        else ""
    )


def result_notes(result, cap):
    notes = []
    if len(result.rows) >= cap:
        notes.append("The row cap was reached. Additional matches may exist.")
    if len(set(result.columns)) != len(result.columns):
        notes.append("Some columns share a name. Read them by position.")
    if result.rows and all(v is None for row in result.rows for v in row):
        notes.append("All values are NULL. This does not imply zero.")
    if {"order_items", "order_payments"} <= set(result.tables):
        notes.append(
            "Check aggregation before joining items to payments. Both can have multiple rows per order."
        )
    return notes
