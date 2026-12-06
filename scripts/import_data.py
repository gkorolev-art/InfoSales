"""Offline, atomic and idempotent import of the five agreed VКР exports."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone
import duckdb
import openpyxl
from app.config import ANALYTICS_PATH
from app.domain import entity_id, normalize, parse_month
from app.catalog import category_for

FILES = {
    "База прямая реклама.xlsx": "classic",
    "База сп-во.xlsx": "sponsorship",
    "Data_Sponsorship_2025.xlsx": "crm",
    "Data_Sponsorship_2026.xlsx": "crm",
}


def number(v):
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    return None


def ingest(source, target=ANALYTICS_PATH):
    source, target = Path(source), Path(target)
    missing = [n for n in [*FILES, "Справочник_ВИМБ-Palomars.xlsx"] if not (source / n).is_file()]
    if missing:
        raise ValueError("Не найдены обязательные файлы: " + ", ".join(missing))
    mappings = defaultdict(set)
    wb = openpyxl.load_workbook(source / "Справочник_ВИМБ-Palomars.xlsx", read_only=True, data_only=True)
    for a, b in wb.worksheets[0].iter_rows(min_row=2, max_col=2, values_only=True):
        if a is not None and b is not None:
            mappings[normalize(a)].add(str(b).strip())
    wb.close()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".building.duckdb")
    tmp.unlink(missing_ok=True)
    db = duckdb.connect(str(tmp))
    db.execute("BEGIN TRANSACTION")
    db.execute("""CREATE TABLE placements (
      source VARCHAR, source_row INTEGER, kind VARCHAR, advertiser_id VARCHAR, advertiser VARCHAR,
      brand_id VARCHAR, brand VARCHAR, year INTEGER, month INTEGER, channel VARCHAR, holding VARCHAR,
      programme VARCHAR, programme_category VARCHAR, format VARCHAR, distribution VARCHAR,
      quantity DOUBLE, sales_tvr DOUBLE, common_tvr DOUBLE, amount DOUBLE, agency VARCHAR)""")
    manifest = []
    try:
        for filename, source_kind in FILES.items():
            print(f"Импорт: {filename}", flush=True)
            wb = openpyxl.load_workbook(source / filename, read_only=True, data_only=True)
            sheet = wb.worksheets[0]
            rows = sheet.values
            headers = next(rows)
            ix = {str(h): i for i, h in enumerate(headers) if h is not None}
            required = ["Год", "Канал"] + (["Рекламодатель VIMB", "Сумма, руб. без НДС"] if source_kind == "crm" else ["Quantity", "Список брендов"])
            if any(k not in ix for k in required):
                raise ValueError(f"Изменилась схема {filename}: отсутствуют {set(required) - set(ix)}")
            def get(row, key):
                return row[ix[key]] if key in ix else None
            batch, periods, exclusions = [], set(), Counter()
            count, unmapped, ambiguous = 0, 0, 0
            for rowno, row in enumerate(rows, 2):
                if not any(v is not None for v in row[:5]):
                    exclusions["empty"] += 1
                    continue
                year = get(row, "Год")
                month = parse_month(get(row, "Месяц1") or get(row, "Месяц"))
                if not isinstance(year, (int, float)) or year not in range(2000, 2101) or not month:
                    exclusions["invalid_period"] += 1
                    continue
                adv = get(row, "Рекламодатель VIMB") if source_kind == "crm" else get(row, "Рекламодатель" if source_kind == "classic" else "Рекламодатель custom")
                adv = adv or get(row, "Список рекламодателей")
                if not adv or str(adv).startswith("#"):
                    exclusions["missing_advertiser"] += 1
                    continue
                adv = str(adv).strip()
                if source_kind != "crm":
                    mapped = mappings.get(normalize(adv), set())
                    if len(mapped) == 1:
                        adv = next(iter(mapped))
                    elif len(mapped) > 1:
                        ambiguous += 1
                    else:
                        unmapped += 1
                brand = str(get(row, "Бренд" if source_kind == "crm" else "Список брендов") or "").strip()
                if brand.startswith("#"):
                    brand = ""
                kind = source_kind
                if source_kind == "sponsorship":
                    fmt = str(get(row, "Тип") or "")
                    kind = "integration" if "интеграц" in fmt.casefold() else "bumper" if "застав" in fmt.casefold() else "sponsorship_other"
                fmt = str(get(row, "Тип опции") or get(row, "Тип") or get(row, "Ролик тип") or "")
                batch.append((filename, rowno, kind, entity_id("advertiser", adv), adv,
                    entity_id("brand", brand) if brand else None, brand, int(year), month,
                    str(get(row, "Канал") or "Не указан"), str(get(row, "Холдинг 2") or get(row, "Холдинг") or ""),
                    str(get(row, "Программа для аналитики") or get(row, "Программа 2") or get(row, "Программа") or ""),
                    str(get(row, "Программа категория") or ""), fmt,
                    str(get(row, "Распространение") or get(row, "Ролик распространение") or get(row, "Блок распространение") or ""),
                    number(get(row, "Вых. в месяц") if source_kind == "crm" else get(row, "Quantity")),
                    number(get(row, "Std. TVR Sales by break (20)") if source_kind == "classic" else get(row, "Std. Sales TVR (20)") if source_kind == "sponsorship" else None),
                    number(get(row, "Std.TVR 25-49 (20)")) if source_kind == "classic" else None,
                    number(get(row, "Сумма, руб. без НДС")) if source_kind == "crm" else None,
                    str(get(row, "Агентство") or "")))
                periods.add(f"{int(year)}-{month:02d}")
                count += 1
                if len(batch) >= 5000:
                    db.executemany("INSERT INTO placements VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                    batch.clear()
            if batch:
                db.executemany("INSERT INTO placements VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
            wb.close()
            manifest.append({"file": filename, "kind": source_kind, "rows": count, "periods": sorted(periods), "excluded": dict(exclusions), "unmapped_rows": unmapped, "ambiguous_mapping_rows": ambiguous, "sha256": hashlib.sha256((source / filename).read_bytes()).hexdigest()})
        # A semicolon means co-mentioned brands, not a new combined brand. Keep the
        # relationship separate so a placement is counted once per queried brand.
        db.execute("CREATE TABLE placement_brands (source VARCHAR, source_row INTEGER, brand_id VARCHAR, brand VARCHAR)")
        links = []
        for src, rownum, raw in db.execute("SELECT source,source_row,brand FROM placements WHERE brand!=''").fetchall():
            unique = {normalize(part): part.strip() for part in raw.split(';') if normalize(part)}
            links.extend((src, rownum, entity_id('brand', part), part) for part in unique.values())
            if len(links) >= 5000:
                db.executemany("INSERT INTO placement_brands VALUES (?,?,?,?)", links)
                links.clear()
        if links:
            db.executemany("INSERT INTO placement_brands VALUES (?,?,?,?)", links)
        db.execute("CREATE INDEX brand_relation ON placement_brands(brand_id)")
        db.execute("""CREATE TABLE entities AS SELECT advertiser_id AS id, MIN(advertiser) AS name, 'advertiser' AS kind FROM placements GROUP BY advertiser_id
            UNION ALL SELECT brand_id AS id, MIN(brand) AS name, 'brand' AS kind FROM placement_brands GROUP BY brand_id""")
        db.execute("ALTER TABLE entities ADD COLUMN normalized VARCHAR")
        db.execute("ALTER TABLE entities ADD COLUMN category VARCHAR")
        entries = db.execute("SELECT id,name FROM entities").fetchall()
        db.executemany("UPDATE entities SET normalized=?,category=? WHERE id=?", [(normalize(n), category_for(n), i) for i, n in entries])
        db.execute("CREATE INDEX adv_lookup ON placements(advertiser_id)")
        db.execute("CREATE INDEX brand_lookup ON placements(brand_id)")
        db.execute("CREATE TABLE metadata (payload VARCHAR)")
        meta = {"imported_at": datetime.now(timezone.utc).isoformat(), "sources": manifest, "entity_count": len(entries), "row_count": sum(x["rows"] for x in manifest), "digital_available": False, "mapping_file": "Справочник_ВИМБ-Palomars.xlsx", "mapping_ambiguous_keys": sum(len(v) > 1 for v in mappings.values())}
        db.execute("INSERT INTO metadata VALUES (?)", [json.dumps(meta, ensure_ascii=False)])
        db.execute("COMMIT")
        db.close()
        os.replace(tmp, target)
        print(json.dumps({"entities": len(entries), "rows": meta["row_count"], "target": str(target)}, ensure_ascii=False))
        return meta
    except Exception:
        db.close()
        tmp.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--source", required=True)
    p.add_argument("--target", default=str(ANALYTICS_PATH))
    args = p.parse_args()
    ingest(args.source, args.target)
