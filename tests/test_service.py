import json
import hashlib
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from app import analytics, config, research, store
from app.domain import normalize, parse_month, valid_inn, entity_id
from app.main import app
from scripts.import_data import ingest


def brand(name="Бренд А"):
    return next(e for e in analytics.search(name) if e["kind"] == "brand" and e["name"] == name)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_normalization_and_identifiers():
    assert normalize('«СпортМАСТЕР»') == 'спортмастер'
    assert parse_month('март.26') == 3
    assert parse_month('Мая') == 5
    assert parse_month(None) is None
    assert valid_inn('7728551528')
    assert not valid_inn('7728551529')


def test_co_branded_placement_is_counted_once_per_brand():
    a = analytics.report(brand(), 202501, 202512)
    b = analytics.report(brand('Бренд Б'), 202501, 202512)
    classic_a = next(x for x in a['blocks'] if x['kind'] == 'classic')
    classic_b = next(x for x in b['blocks'] if x['kind'] == 'classic')
    assert classic_a['quantity'] == 30
    assert classic_a['common_tvr'] == 24
    assert classic_b['quantity'] == 10
    assert classic_a['amount'] is None
    assert classic_a['records'] == 2
    assert all(';' not in e['name'] for e in analytics.search('Бренд'))


def test_crm_is_not_added_to_market_and_mapping_works():
    a = analytics.report(brand(), 202501, 202512)
    crm = next(x for x in a['blocks'] if x['kind'] == 'crm')
    assert crm['amount'] == 1000
    assert crm['quantity'] == 1
    assert any(e['name'] == 'Группа канон' for e in a['related'])
    integration = next(x for x in a['blocks'] if x['kind'] == 'integration')
    assert integration['quantity'] == 3
    assert integration['sales_tvr'] is None
    zero = analytics.report(brand(), 202601, 202612)
    assert zero['blocks'][0]['amount'] == 0
    assert analytics.metadata()['sources'][2]['excluded']['invalid_period'] == 1


def test_missing_records_and_unmatched_are_distinct():
    assert analytics.report(brand(), 202401, 202412)['status'] == 'no_records'
    assert analytics.report({'id':'none','kind':'research'},202501,202512)['status'] == 'unmatched'


def test_import_is_idempotent_and_atomic_on_schema_error(imported_data):
    source, rows, workbook = imported_data
    before = analytics.metadata()['row_count']
    with patch('scripts.import_data.openpyxl.load_workbook', side_effect=workbook):
        ingest(source)
    assert analytics.metadata()['row_count'] == before
    digest = hashlib.sha256(config.ANALYTICS_PATH.read_bytes()).hexdigest()
    with patch('scripts.import_data.openpyxl.load_workbook', side_effect=workbook):
        original = rows['База прямая реклама.xlsx'][0][:]
        rows['База прямая реклама.xlsx'][0][0] = 'schema changed'
        try:
            with pytest.raises(ValueError):
                ingest(source)
        finally:
            rows['База прямая реклама.xlsx'][0] = original
    assert hashlib.sha256(config.ANALYTICS_PATH.read_bytes()).hexdigest() == digest


def test_card_api_filters_and_export(client):
    e = brand()
    r = client.get(f"/api/entities/{e['id']}?start=202501&end=202501")
    assert r.status_code == 200
    assert next(b for b in r.json()['report']['blocks'] if b['kind']=='classic')['quantity'] == 10
    assert client.get(f"/api/entities/{e['id']}?start=202513").status_code == 422
    assert client.get(f"/api/entities/{e['id']}?start=202601&end=202501").status_code == 422
    assert client.get('/api/entities/missing').status_code == 404
    assert client.get(f"/api/entities/{e['id']}/export").json()['notes']


def test_facts_feedback_and_review_persist(client):
    eid = brand()['id']
    data = {'kind':'contact','label':'Деловой контакт','value':'hello@example.com','url':'https://example.com/contacts'}
    response = client.post(f'/api/entities/{eid}/facts',json=data)
    assert response.status_code == 200
    fid = response.json()['id']
    assert client.post(f'/api/entities/{eid}/facts/{fid}/review',json={'status':'reviewed'}).status_code == 200
    assert next(f for f in store.get_facts(eid) if f['id']==fid)['status'] == 'reviewed'
    data['url'] = 'javascript:alert(1)'
    assert client.post(f'/api/entities/{eid}/facts',json=data).status_code == 422
    data['url'] = 'https://example.com'
    data['inn'] = '1234567890'
    assert client.post(f'/api/entities/{eid}/facts',json=data).status_code == 422
    assert client.post('/api/feedback',json={'rating':4,'entity_id':eid,'comment':'Удобно'}).status_code == 200
    assert store.query('SELECT COUNT(*) AS n FROM feedback')[0]['n'] >= 1


def test_competitors_and_no_api_keys(client):
    eid = brand()['id']
    competitor = brand('Бренд В')['id']
    r=client.get(f'/api/entities/{eid}/competitors?manual=true&ids={competitor}').json()
    assert r['status']=='ready'
    assert len(r['candidates'])==1
    assert client.get(f'/api/entities/{eid}/competitors?manual=true').json()['candidates']==[]
    assert client.post(f'/api/entities/{eid}/research',json={}).status_code==503
    assert client.get('/api/meta').json()['search_enabled'] is False


def test_csrf_and_auth(client):
    assert client.post('/api/feedback',json={'rating':4},headers={'Origin':'https://evil.example'}).status_code==403
    assert client.post('/api/feedback',content='rating=4',headers={'Content-Type':'text/plain'}).status_code==415
    with patch('app.main.USERS',{'tester':'long-test-password'}):
        assert client.get('/api/meta').status_code==401
        assert client.get('/api/meta',auth=('tester','wrong')).status_code==401
        assert client.get('/api/meta',auth=('tester','long-test-password')).status_code==200
        assert client.get('/api/admin/export/events',auth=('tester','long-test-password')).status_code==403
    with patch('app.main.USERS',{}):
        with TestClient(app,client=('192.168.1.20',5000)) as remote:
            assert remote.get('/api/meta').status_code==403


def test_read_only_concurrent_queries():
    def query(_):
        return analytics.report(brand(),202501,202512)['blocks'][0]['records']
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert len(list(pool.map(query,range(8))))==8


def test_ssrf_blocks_local_and_mixed_dns_answers():
    with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',80))]):
        with pytest.raises(ValueError):
            research.safe_host('http://anything.example/')
    with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('93.184.216.34',443)),(2,1,6,'',('10.0.0.1',443))]):
        with pytest.raises(ValueError):
            research.safe_host('https://anything.example/')
    with pytest.raises(ValueError):
        research.safe_host('https://example.com:8888/')


def test_model_requires_exact_evidence_and_allowed_source():
    evidence=[{'url':'https://example.com','snippet':'Публичный факт','text':''}]
    mock_response=type('R',(),{'raise_for_status':lambda self:None,'json':lambda self:{'choices':[{'message':{'content':json.dumps({'facts':[
        {'kind':'positioning','value':'Публичный факт','evidence':'Публичный факт','url':'https://example.com'},
        {'kind':'contact','value':'invented@example.com','evidence':'invented','url':'https://example.com'},
        {'kind':'legal_entity','value':'Компания','evidence':'Публичный факт','url':'https://evil.example'},
    ]})}}]}})()
    with patch('httpx.Client.post',return_value=mock_response):
        facts=research.extract_with_llm('Бренд',evidence)
    assert len(facts)==1
    assert facts[0]['kind']=='positioning'


def test_research_saves_candidates_and_preserves_partial_results(client):
    import uuid
    eid = brand()['id']
    e = brand()
    def make_job():
        jid, t = uuid.uuid4().hex, store.now()
        store.execute("INSERT INTO jobs VALUES (:id,:e,'queued','Ожидает','{}',:t,:t)",{'id':jid,'e':eid,'t':t})
        return jid
    result=[{'title':'Публичный источник','url':'https://example.com/brand','snippet':'Публичный факт'}]
    with patch('app.research.brave_search',return_value=result), patch('app.research.fetch_page',return_value='Публичный факт'), patch('app.research.time.sleep'), patch.object(config,'LLM_KEY',''), patch.object(config,'DADATA_KEY',''):
        jid=make_job()
        research.run(jid,e)
    job=store.query('SELECT * FROM jobs WHERE id=:id',{'id':jid})[0]
    assert job['status']=='completed'
    assert any(f['kind']=='search_result' and f['status']=='candidate' for f in store.get_facts(eid))
    with patch('app.research.brave_search',side_effect=[result,RuntimeError(),RuntimeError(),RuntimeError()]), patch('app.research.fetch_page',side_effect=ValueError()), patch('app.research.time.sleep'), patch.object(config,'LLM_KEY',''), patch.object(config,'DADATA_KEY',''):
        jid=make_job()
        research.run(jid,e)
    assert store.query('SELECT status FROM jobs WHERE id=:id',{'id':jid})[0]['status']=='partial'
    assert any(f['kind']=='search_result' for f in store.get_facts(eid))


def test_job_submission_reuses_pending_job(client):
    eid=brand()['id']
    with patch.object(config,'SEARCH_KEY','test-key'), patch('app.research.submit') as submit:
        one=client.post(f'/api/entities/{eid}/research',json={})
        two=client.post(f'/api/entities/{eid}/research',json={})
        assert one.status_code==200
        assert two.json()['id']==one.json()['id']
        assert submit.call_count==1
    store.job_update(one.json()['id'],'completed','Тест закончен')


def test_labelled_contact_channels_and_employee_links():
    source = "https://example.com/contacts/"
    text = "Справочная служба: +7 (495) 123 45 67 Отдел маркетинга: team@example.com Отдел кадров: hr@example.com"
    facts = list(research.official_contacts(text, source))
    assert [(f["kind"], f["value"]) for f in facts] == [
        ("marketing_contact", "team@example.com"),
        ("contact", "+7 (495) 123 45 67"),
    ]
    employees = list(research.tenchat_employee_links("Пример", "https://tenchat.ru/123", [
        ('Иван Иванов Специалист в ООО "Пример"', "https://tenchat.ru/456"),
        ('Другой специалист в ООО "Другая компания"', "https://tenchat.ru/789"),
    ]))
    assert [f["value"] for f in employees] == ["https://tenchat.ru/456"]
