from app import analytics, store


def seed():
    # These are verified preparation facts, not simulated research or inferred legal ownership.
    seeds = [
        ("СПОРТМАСТЕР", [
            {"kind": "website", "label": "Официальный сайт", "value": "https://www.sportmaster.ru/", "url": "https://www.sportmaster.ru/contacts/"},
            {"kind": "legal_entity", "label": "Оператор интернет-магазина", "value": "ООО «Спортмастер»", "inn": "7728551528", "url": "https://www.sportmaster.ru/personaldataprocessing/", "evidence": "На сайте оператором указан ООО «Спортмастер», ИНН 7728551528."},
            {"kind": "contact", "label": "Реклама и маркетинг", "value": "advertising@sportmaster.ru", "url": "https://www.sportmaster.ru/contacts/", "evidence": "По рекламе и маркетингу advertising@sportmaster.ru"},
        ]),
        ("ВТБ", [
            {"kind": "website", "label": "Официальный сайт", "value": "https://www.vtb.ru/", "url": "https://www.vtb.ru/about/bank/general/"},
            {"kind": "contact", "label": "Общий канал: справки и предложения", "value": "info@vtb.ru", "url": "https://www.vtb.ru/about/bank/general/", "evidence": "Общий контакт, не подтверждён как контакт отдела маркетинга."},
        ]),
    ]
    for name, facts in seeds:
        matches = [e for e in analytics.search(name) if e["normalized"] == name.casefold()]
        for e in matches:
            store.ensure_profile(e)
            for i, f in enumerate(facts):
                store.add_fact(e["id"], {**f, "status": "prepared", "origin": "pilot_preparation", "checked_at": "2026-12-02T00:00:00+03:00"}, fid=f"seed-{e['id']}-{i}")
