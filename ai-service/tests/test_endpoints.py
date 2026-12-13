"""Adım 1 uç nokta testleri. Lifespan çalıştırılmaz (TestClient context manager'sız kullanılır),
yani gerçek API'ye bağlanılmaz; önbellek elle doldurulur."""
from fastapi.testclient import TestClient

from app import main
from app.cache import CacheEntry
from app.models import Snapshot
from tests.test_cache import make_snapshot

client = TestClient(main.app)


def test_onbellek_yokken_chat_503_doner(monkeypatch):
    monkeypatch.setattr(main.cache, "_entry", None)
    r = client.post("/chat", json={"conversation_id": "c1", "message": "DC fiyatı?"})
    assert r.status_code == 503


def test_onbellek_varken_health_ozet_doner(monkeypatch):
    monkeypatch.setattr(main.cache, "_entry", CacheEntry(snapshot=Snapshot.model_validate(make_snapshot(4, chunks=3))))
    monkeypatch.setattr(main.cache.state, "loaded", True)
    body = client.get("/health").json()
    assert body["cache_loaded"] is True
    assert body["chunks"] == 3


def test_reload_202_doner_ve_arka_planda_yenileme_baslatir(monkeypatch):
    calls = []
    monkeypatch.setattr(main.cache, "schedule_reload", lambda reason: calls.append(reason))
    r = client.post("/cache/reload", json={"config_version": 12})
    assert r.status_code == 202
    assert calls == ["notify:12"]


def test_reload_gercek_schedule_ile_event_loop_hatasi_vermez(monkeypatch):
    """'no running event loop' hatasının tekrar etmediğini doğrular."""
    async def fake_reload(reason):
        return True
    monkeypatch.setattr(main.cache, "reload", fake_reload)
    r = client.post("/cache/reload", json={"config_version": 13})
    assert r.status_code == 202
