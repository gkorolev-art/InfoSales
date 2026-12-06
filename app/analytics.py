import json
from contextlib import contextmanager
import duckdb
from app.config import ANALYTICS_PATH
from app.domain import normalize
from app.catalog import ALIASES


@contextmanager
def connection():
    db = duckdb.connect(str(ANALYTICS_PATH), read_only=True)
    try:
        yield db
    finally:
        db.close()


def records(cursor):
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def metadata():
    if not ANALYTICS_PATH.exists():
        return {"ready": False, "sources": [], "entity_count": 0, "row_count": 0, "digital_available": False}
    with connection() as db:
        return {"ready": True, **json.loads(db.execute("SELECT payload FROM metadata").fetchone()[0])}


def search(q, limit=20):
    if not ANALYTICS_PATH.exists():
        return []
    q = normalize(ALIASES.get(normalize(q), q))
    if not q:
        return []
    with connection() as db:
        return records(db.execute("""SELECT * FROM entities WHERE contains(normalized, ?)
           ORDER BY CASE WHEN normalized=? THEN 0 ELSE 1 END, CASE WHEN kind='brand' THEN 0 ELSE 1 END, length(name), name LIMIT ?""", [q, q, limit]))


def entity(eid):
    if not ANALYTICS_PATH.exists():
        return None
    with connection() as db:
        rows = records(db.execute("SELECT * FROM entities WHERE id=?", [eid]))
    return rows[0] if rows else None


def competitor_options(category=None):
    if not ANALYTICS_PATH.exists():
        return []
    with connection() as db:
        if category is None:
            return [row[0] for row in db.execute(
                "SELECT DISTINCT category FROM entities WHERE kind='brand' AND category<>'' ORDER BY category"
            ).fetchall()]
        return records(db.execute(
            "SELECT id,name FROM entities WHERE kind='brand' AND category=? ORDER BY name,id", [category]
        ))


def scope(e):
    return "brand_id" if e["kind"] == "brand" else "advertiser_id"


def predicate(e, alias="placements"):
    if e["kind"] == "brand":
        return f"EXISTS (SELECT 1 FROM placement_brands pb WHERE pb.source={alias}.source AND pb.source_row={alias}.source_row AND pb.brand_id=?)"
    return f"{alias}.advertiser_id=?"


def report(e, start, end):
    meta = metadata()
    if not meta["ready"] or e["kind"] == "research":
        return {"status": "unmatched", "blocks": [], "coverage": meta["sources"], "digital": "source_unavailable", "related": []}
    col = scope(e)
    params = [e["id"], start, end]
    where = f"{predicate(e)} AND (year*100+month) BETWEEN ? AND ?"
    with connection() as db:
        totals = records(db.execute(f"""SELECT kind, COUNT(*) AS records, SUM(quantity) AS quantity,
           SUM(sales_tvr) AS sales_tvr, SUM(common_tvr) AS common_tvr, SUM(amount) AS amount,
           COUNT(DISTINCT channel) AS channels, COUNT(DISTINCT programme) FILTER (WHERE programme!='') AS programmes,
           MIN(year*100+month) AS first_period, MAX(year*100+month) AS last_period
           FROM placements WHERE {where} GROUP BY kind ORDER BY kind""", params))
        for block in totals:
            bp = [*params, block["kind"]]
            block["by_channel"] = records(db.execute(f"""SELECT channel, holding, SUM(quantity) AS quantity,
              SUM(sales_tvr) AS sales_tvr, SUM(common_tvr) AS common_tvr, SUM(amount) AS amount
              FROM placements WHERE {where} AND kind=? GROUP BY channel, holding ORDER BY SUM(quantity) DESC NULLS LAST""", bp))
            block["by_month"] = records(db.execute(f"""SELECT year, month, SUM(quantity) AS quantity, SUM(amount) AS amount,
              SUM(common_tvr) AS common_tvr FROM placements WHERE {where} AND kind=? GROUP BY year,month ORDER BY year,month""", bp))
            block["by_programme"] = records(db.execute(f"""SELECT programme, channel, format, SUM(quantity) AS quantity, SUM(amount) AS amount
              FROM placements WHERE {where} AND kind=? AND programme!='' GROUP BY programme,channel,format ORDER BY SUM(quantity) DESC NULLS LAST LIMIT 30""", bp))
            block["sources"] = records(db.execute(f"SELECT source, COUNT(*) AS records, MIN(source_row) AS first_source_row FROM placements WHERE {where} AND kind=? GROUP BY source", bp))
        if e["kind"] == "brand":
            related = records(db.execute(f"""SELECT DISTINCT e.id,e.name,e.kind,e.category FROM placements p JOIN entities e ON p.advertiser_id=e.id
               WHERE {predicate(e, 'p')} LIMIT 50""", [e["id"]]))
        else:
            related = records(db.execute("""SELECT DISTINCT e.id,e.name,e.kind,e.category FROM placements p
               JOIN placement_brands pb ON pb.source=p.source AND pb.source_row=p.source_row
               JOIN entities e ON pb.brand_id=e.id WHERE p.advertiser_id=? LIMIT 50""", [e["id"]]))
        samples = records(db.execute(f"""SELECT source,source_row,kind,advertiser,brand,year,month,channel,programme,format,distribution,quantity,
          sales_tvr,common_tvr,amount,agency FROM placements WHERE {where} ORDER BY year DESC,month DESC LIMIT 100""", params))
    return {"status": "found" if totals else "no_records", "blocks": totals, "coverage": meta["sources"], "digital": "source_unavailable", "related": related, "samples": samples}


def competitors(e, start, end, selected=None):
    if not ANALYTICS_PATH.exists():
        return {"status": "source_unavailable", "candidates": [], "rows": []}
    with connection() as db:
        if selected is not None:
            ids = [x for x in dict.fromkeys(selected) if x != e["id"]][:10]
            candidates = records(db.execute(f"SELECT * FROM entities WHERE id IN ({','.join('?' for _ in ids)})", ids)) if ids else []
            basis = "Выбраны пользователем; проверьте сопоставимость товарного сегмента и рынка."
        elif e.get("category"):
            candidates = records(db.execute("SELECT * FROM entities WHERE category=? AND kind=? AND id!=? ORDER BY name LIMIT 10", [e["category"], e["kind"], e["id"]]))
            basis = "Ручной справочник товарных категорий для пилота. Состав можно изменить."
        else:
            return {"status": "category_unknown", "candidates": [], "rows": [], "basis": "Категория не определена. Добавьте конкурентов поиском."}
        rows = []
        for c in [e, *candidates]:
            if c["kind"] == "research":
                continue
            data = records(db.execute(f"""SELECT kind, SUM(quantity) AS quantity, SUM(common_tvr) AS common_tvr,
                SUM(amount) AS amount, COUNT(*) AS records FROM placements WHERE {predicate(c)} AND (year*100+month) BETWEEN ? AND ? GROUP BY kind""", [c["id"], start, end]))
            rows.append({"entity": c, "metrics": data})
    return {"status": "ready" if candidates else "no_competitors", "candidates": candidates, "rows": rows, "basis": basis}
