import os
import tempfile

# Set before application imports so tests never touch the user's pilot records.
TEST_ROOT = tempfile.TemporaryDirectory(prefix="infosales-tests-")
os.environ["DATA_DIR"] = TEST_ROOT.name
os.environ["DATABASE_URL"] = "sqlite:///" + TEST_ROOT.name + "/test.sqlite3"
os.environ["AUTH_USERS"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["BRAVE_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""
os.environ["SEARCH_PROVIDER"] = "brave"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_PROVIDER"] = "openai-compatible"
os.environ["LLM_MODEL"] = "test-model"
os.environ["DADATA_API_KEY"] = ""

import pytest
from types import SimpleNamespace
from scripts.import_data import ingest, FILES
from app import analytics, config


@pytest.fixture(scope="session", autouse=True)
def imported_data():
    from unittest.mock import patch
    source = config.DATA_DIR / "source"
    source.mkdir()
    for name in [*FILES, "Справочник_ВИМБ-Palomars.xlsx"]:
        (source / name).write_bytes(b"test input")
    rows = {
      "База прямая реклама.xlsx": [
        ["Канал","Список рекламодателей","Список брендов","Год","Месяц1","Quantity","Std. TVR Sales by break (20)","Std.TVR 25-49 (20)","Рекламодатель","Холдинг"],
        ["Канал А","Группа","Бренд А; Бренд Б",2025,"янв.25",10,12,8,"Группа","Холдинг"],
        ["Канал Б","Группа","Бренд А",2025,"фев.25",20,24,16,"Группа","Холдинг"],
        ["Канал А","Конкурент","Бренд В",2025,"янв.25",5,6,4,"Конкурент","Холдинг"],
      ],
      "База сп-во.xlsx": [
        ["Канал","Год","Месяц","Список рекламодателей","Список брендов","Тип","Quantity","Программа 2","Рекламодатель custom","Std. Sales TVR (20)"],
        ["Канал А",2025,"март.25","Группа","Бренд А","Интеграция",3,"Шоу","Группа",None],
        ["Канал А",2025,"март.25","Группа","Бренд А","Заставка",4,"Шоу","Группа",2],
      ],
      "Data_Sponsorship_2025.xlsx": [
        ["Год","Месяц","Канал","Рекламодатель VIMB","Бренд","Сумма, руб. без НДС","Вых. в месяц","Тип опции"],
        [2025,"январь","Канал А","Группа канон","Бренд А",1000,1,"Интеграции"],
        [2025,None,"Канал А","Группа канон","Бренд А",9000,1,"Интеграции"],
      ],
      "Data_Sponsorship_2026.xlsx": [
        ["Год","Месяц","Канал","Рекламодатель VIMB","Бренд","Сумма, руб. без НДС","Вых. в месяц"],
        [2026,"январь","Канал А","Группа канон","Бренд А",0,0],
      ],
    }
    def workbook(path, **kwargs):
        if "Справочник" in str(path):
            s = SimpleNamespace(iter_rows=lambda **kw: iter([("Группа", "Группа канон")]))
        else:
            s = SimpleNamespace(values=iter(rows[path.name]))
        return SimpleNamespace(worksheets=[s], close=lambda: None)
    with patch("scripts.import_data.openpyxl.load_workbook", side_effect=workbook):
        ingest(source)
    return source, rows, workbook
