import json
import os
import sys
import tempfile
import socket
import threading
from io import BytesIO

import app as backend

SONG = {
    "id": "abc123",
    "title": "Test Nasheed",
    "channel": "Test Channel",
    "thumbnail": "https://example.com/a.jpg",
    "duration": 120,
    "duration_string": "2:00",
    "url": "https://www.youtube.com/watch?v=abc123",
}


def store_file(sid, name="nasheed.mp3"):
    backend.ensure_dirs()
    path = os.path.join(backend.DOWNLOAD_DIR, name)
    with open(path, "wb") as f:
        f.write(b"0123456789")
    song = dict(SONG, id=sid, filepath=path)
    lib = backend.load_lib()
    lib["songs"].append(song)
    backend.save_lib(lib)
    return path


def test_version(client):
    d = client.get("/api/version").get_json()
    assert d["name"] == "Quran"
    assert d["version"]


def test_cache_counts_and_clear(client):
    backend._stream_cache["abc"] = "https://x"
    backend._quran_cache["surah:1"] = {"ok": 1}
    backend._provided_cache["items"] = [{"id": "p1"}]
    backend._update_cache["releases"] = [{"tag": "v1"}]

    assert client.get("/api/cache").get_json() == {"entries": 4}

    r = client.post("/api/cache/clear")
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "entries": 0}
    assert client.get("/api/cache").get_json() == {"entries": 0}
    assert backend._stream_cache == {}
    assert backend._quran_cache == {}
    assert backend._provided_cache == {"expires": 0, "items": []}
    assert backend._update_cache == {"at": 0, "releases": None}


def test_cache_clear_when_empty(client):
    assert client.post("/api/cache/clear").get_json() == {"ok": True, "entries": 0}


def test_library_add_fav_remove(client):
    assert client.post("/api/library/add", json=SONG).get_json() == {"ok": True}
    lib = client.get("/api/library").get_json()
    assert [s["id"] for s in lib["songs"]] == ["abc123"]
    assert lib["songs"][0]["favorite"] is False

    client.post("/api/library/add", json=SONG)
    assert len(client.get("/api/library").get_json()["songs"]) == 1

    assert client.post("/api/library/add", json={"id": "bad id!"}).status_code == 400

    assert client.post("/api/library/fav/abc123").get_json() == {"favorite": True}
    assert client.post("/api/library/fav/abc123").get_json() == {"favorite": False}
    assert client.post("/api/library/fav/missing").status_code == 404

    assert client.post("/api/library/remove/abc123").get_json() == {"ok": True}
    assert client.get("/api/library").get_json()["songs"] == []


def test_library_remove_cleans_playlists(client):
    client.post("/api/library/add", json=SONG)
    client.post("/api/playlists/create", json={"name": "Chill"})
    client.post("/api/playlists/Chill/add", json=SONG)
    client.post("/api/library/remove/abc123")
    assert client.get("/api/playlists").get_json()[0]["songs"] == []


def test_library_remove_deletes_stored_file(client):
    path = store_file("abc123")
    assert os.path.isfile(path)
    client.post("/api/library/remove/abc123")
    assert not os.path.exists(path)


def test_library_remove_keeps_file_outside_data_dir(client):
    outside = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    outside.write(b"x")
    outside.close()
    song = dict(SONG, filepath=outside.name)
    lib = backend.load_lib()
    lib["songs"].append(song)
    backend.save_lib(lib)
    client.post("/api/library/remove/abc123")
    assert os.path.isfile(outside.name)
    os.remove(outside.name)


def test_file_serves_plain_and_range(client):
    store_file("abc123")

    r = client.get("/api/file/abc123")
    assert r.status_code == 200
    assert r.data == b"0123456789"
    assert r.mimetype == "audio/mpeg"

    r = client.get("/api/file/abc123", headers={"Range": "bytes=0-3"})
    assert r.status_code == 206
    assert r.headers["Content-Range"] == "bytes 0-3/10"
    assert r.data == b"0123"

    assert client.get("/api/file/missing").status_code == 404


def test_file_without_stored_copy_is_404(client):
    client.post("/api/library/add", json=SONG)
    assert client.get("/api/file/abc123").status_code == 404


def test_playlists_roundtrip(client):
    assert client.post("/api/playlists/create", json={"name": "Chill"}).get_json() == {"ok": True}
    client.post("/api/playlists/create", json={"name": "Chill"})
    assert [p["name"] for p in client.get("/api/playlists").get_json()] == ["Chill"]

    client.post("/api/playlists/Chill/add", json=SONG)
    assert [s["id"] for s in client.get("/api/playlists").get_json()[0]["songs"]] == ["abc123"]

    client.post("/api/playlists/Chill/add", json=SONG)
    assert len(client.get("/api/playlists").get_json()[0]["songs"]) == 1

    client.post("/api/playlists/Chill/remove/abc123")
    assert client.get("/api/playlists").get_json()[0]["songs"] == []

    client.post("/api/playlists/Chill/add", json=SONG)
    client.post("/api/playlists/rename", json={"old": "Chill", "new": "Focus"})
    assert [p["name"] for p in client.get("/api/playlists").get_json()] == ["Focus"]

    client.post("/api/playlists/delete", json={"name": "Focus"})
    assert client.get("/api/playlists").get_json() == []


def test_playlist_errors(client):
    assert client.post("/api/playlists/create", json={"name": " "}).status_code == 400
    assert client.post("/api/playlists/Nope/add", json=SONG).status_code == 404
    assert client.post("/api/playlists/Nope/add", json={"id": "x y"}).status_code == 400
    assert client.post("/api/playlists/Nope/remove/x").status_code == 404
    assert client.post("/api/playlists/delete", json={"name": "Nope"}).status_code == 404
    assert client.post("/api/playlists/delete", json={}).status_code == 400
    assert client.post("/api/playlists/rename", json={"old": "Nope", "new": "X"}).status_code == 404
    assert client.post("/api/playlists/rename", json={"old": "", "new": ""}).status_code == 400


def test_library_clear_wipes_library_and_files(client):
    path = store_file("abc123")
    client.post("/api/playlists/create", json={"name": "Chill"})
    client.post("/api/playlists/Chill/add", json=SONG)
    backend.ensure_dirs()
    orphan = os.path.join(backend.LOCAL_DIR, "orphan.art.jpg")
    with open(orphan, "wb") as f:
        f.write(b"x")
    before = sum(
        len(os.listdir(d))
        for d in (backend.DOWNLOAD_DIR, backend.LOCAL_DIR)
        if os.path.isdir(d)
    )

    r = client.post("/api/library/clear")
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True
    assert d["songs"] == 1
    assert d["files"] == before

    assert client.get("/api/library").get_json()["songs"] == []
    assert client.get("/api/playlists").get_json() == []
    assert not os.path.exists(path)
    assert not os.path.exists(orphan)
    for directory in (backend.DOWNLOAD_DIR, backend.LOCAL_DIR):
        if os.path.isdir(directory):
            assert os.listdir(directory) == []


def test_library_clear_keeps_files_outside_data_dir(client):
    outside = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    outside.write(b"x")
    outside.close()
    lib = backend.load_lib()
    lib["songs"].append(dict(SONG, filepath=outside.name))
    backend.save_lib(lib)

    r = client.post("/api/library/clear")
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True
    assert d["songs"] == 1
    assert client.get("/api/library").get_json()["songs"] == []
    assert os.path.isfile(outside.name)
    os.remove(outside.name)


def test_library_clear_keeps_local_when_excluded(client):
    path = store_file("abc123")
    backend.ensure_dirs()
    local_path = os.path.join(backend.LOCAL_DIR, "imported.mp3")
    with open(local_path, "wb") as f:
        f.write(b"x")
    lib = backend.load_lib()
    lib["songs"].append({"id": "loc1", "title": "Imported", "local": True, "filepath": local_path})
    lib["playlists"].append({"name": "Chill", "songs": []})
    backend.save_lib(lib)

    r = client.post("/api/library/clear", json={"local": False})
    d = r.get_json()
    assert d["ok"] is True
    assert d["songs"] == 1
    assert d["playlists"] == 1

    lib = client.get("/api/library").get_json()
    assert [s["id"] for s in lib["songs"]] == ["loc1"]
    assert lib["playlists"] == []
    assert not os.path.exists(path)
    assert os.path.isfile(local_path)


def test_library_clear_strips_downloads_but_keeps_nasheeds(client):
    path = store_file("abc123")
    client.post("/api/playlists/create", json={"name": "Chill"})

    r = client.post(
        "/api/library/clear",
        json={"nasheeds": False, "playlists": False, "downloads": True, "local": False},
    )
    d = r.get_json()
    assert d["ok"] is True
    assert d["songs"] == 0
    assert d["playlists"] == 0
    assert not os.path.exists(path)

    lib = client.get("/api/library").get_json()
    assert len(lib["songs"]) == 1
    assert "filepath" not in lib["songs"][0]
    assert not lib["songs"][0].get("downloaded")
    assert [p["name"] for p in lib["playlists"]] == ["Chill"]


def test_library_clear_rejects_bad_options(client):
    assert client.post("/api/library/clear", json={"local": "yes"}).status_code == 400
    assert client.post("/api/library/clear", json={"nasheeds": 1}).status_code == 400


def test_open_blocks_non_youtube(client):
    for url in (
        "https://evil.example.com/x",
        "http://www.youtube.com/watch?v=x",
        "javascript:alert(1)",
        "",
    ):
        r = client.post("/api/open", json={"url": url})
        assert r.status_code == 400, url
        assert r.get_json() == {"ok": False, "error": "blocked"}


def test_origin_guard_allows_loopback(client):
    r = client.get(
        "/api/version",
        headers={"Host": "127.0.0.1:5000", "Origin": "http://127.0.0.1:5000"},
    )
    assert r.status_code == 200
    r = client.get("/api/version", headers={"Host": "localhost:5000", "Origin": "tauri://localhost"})
    assert r.status_code == 200


def test_origin_guard_blocks_cross_origin(client):
    r = client.get("/api/version", headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 403


def test_origin_guard_blocks_other_local_ports_on_form_mutations(client):
    client.post("/api/library/add", json=SONG)
    headers = {"Host": "localhost:5000", "Origin": "http://localhost:3000"}
    cleared = client.post(
        "/api/library/clear", data="", content_type="application/x-www-form-urlencoded", headers=headers
    )
    assert cleared.status_code == 403
    assert [song["id"] for song in client.get("/api/library").get_json()["songs"]] == [SONG["id"]]
    uploaded = client.post(
        "/api/local", data={"file": (BytesIO(b"not-audio"), "attack.mp3")}, headers=headers
    )
    assert uploaded.status_code == 403


def test_origin_guard_requires_exact_local_port(client):
    headers = {"Host": "localhost:5000", "Origin": "http://localhost:5000"}
    assert client.get("/api/version", headers=headers).status_code == 200
    assert client.post("/api/cache/clear", headers=headers).status_code == 200
    assert client.get("/api/version", headers={"Host": "attacker.example:5000"}).status_code == 403


def test_private_permissions_and_discord_frame_limit(client):
    if os.name == "posix":
        backend.ensure_dirs()
        path = store_file("private")
        backend._secure_data_permissions()
        assert os.stat(backend.DATA_DIR).st_mode & 0o777 == 0o700
        assert os.stat(backend.DOWNLOAD_DIR).st_mode & 0o777 == 0o700
        assert os.stat(path).st_mode & 0o777 == 0o600
        assert os.stat(backend.LIB_FILE).st_mode & 0o777 == 0o600
        backend._discord_pref_save({"enabled": True})
        assert os.stat(backend._DISCORD_PREF_FILE).st_mode & 0o777 == 0o600

        imported = client.post("/api/local", data={"file": (BytesIO(b"mp3data"), "import.mp3")})
        assert imported.status_code == 200
        import_path = imported.get_json()["song"]["filepath"]
        assert os.stat(import_path).st_mode & 0o777 == 0o600

    bridge = backend.DiscordBridge.__new__(backend.DiscordBridge)
    bridge._lock = threading.Lock()
    bridge._sock = None
    bridge._connected = False
    bridge._last_sent = None
    reader, writer = socket.socketpair()
    bridge._sock = reader
    thread = threading.Thread(target=bridge._reader, args=(reader,))
    thread.start()
    writer.sendall((1).to_bytes(4, "little") + (bridge.MAX_FRAME_BYTES + 1).to_bytes(4, "little"))
    thread.join(timeout=2)
    writer.close()
    assert not thread.is_alive()
    assert bridge._sock is None
def test_origin_guard_allows_lan_ip_host_when_bound_wide(monkeypatch):
    monkeypatch.setattr(backend, "_BIND", "0.0.0.0")
    r = backend.app.test_client().get(
        "/api/version", headers={"Host": "192.168.1.20:5000", "Origin": "http://192.168.1.20:5000"}
    )
    assert r.status_code == 200
    r = backend.app.test_client().get(
        "/api/version", headers={"Host": "192.168.1.20:5000", "Origin": "http://192.168.1.99:5000"}
    )
    assert r.status_code == 403
    r = backend.app.test_client().get("/api/version", headers={"Host": "rebind.example:5000"})
    assert r.status_code == 403


def test_load_lib_recovers_from_corrupt_file():
    with open(backend.LIB_FILE, "w") as f:
        f.write("{not json")
    lib = backend.load_lib()
    assert lib["songs"] == []
    assert any(p["name"] == "Favorites" for p in lib["playlists"])
    assert os.path.exists(backend.LIB_FILE + ".bad-0") or any(
        n.startswith("library.json.bad-") for n in os.listdir(os.path.dirname(backend.LIB_FILE))
    )


def test_load_lib_recovers_from_non_object():
    with open(backend.LIB_FILE, "w") as f:
        f.write("[1, 2, 3]")
    lib = backend.load_lib()
    assert isinstance(lib, dict)
    assert lib["songs"] == []


def _fake_asset_name():
    if sys.platform == "win32":
        return "quran-setup.exe"
    if sys.platform == "darwin":
        return "quran.dmg"
    return "quran.AppImage"


def _fake_release(tag, digest, name=None):
    name = name or _fake_asset_name()
    return {
        "tag": tag,
        "asset": {
            "name": name,
            "url": backend._update_download_url(tag, name),
            "size": 1,
            "digest": digest,
        },
    }


def test_update_refused_without_digest(client, monkeypatch):
    monkeypatch.setattr(backend, "_releases", lambda force=False: ([_fake_release("v9.9.9", "")], None))
    r = client.post("/api/update", json={"tag": "v9.9.9"})
    assert r.status_code == 400
    assert "checksum" in r.get_json()["error"]
    with backend._update_lock:
        assert backend._update_state["state"] != "downloading"


def test_update_accepts_digest_and_run_update_requires_it(client, monkeypatch):
    monkeypatch.setattr(backend, "_releases", lambda force=False: ([_fake_release("v9.9.9", "sha256:00" * 32)], None))
    r = client.post("/api/update", json={"tag": "v9.9.9"})
    assert r.status_code == 200
    assert backend._update_state["state"] == "downloading"
    with backend._update_lock:
        backend._update_state["state"] = "idle"
    name = _fake_asset_name()
    backend._run_update("v9.9.9", backend._update_download_url("v9.9.9", name), name, 1, digest="")
    assert backend._update_state["state"] == "error"
    assert "checksum" in backend._update_state["error"]
    with backend._update_lock:
        backend._update_state["state"] = "idle"


def test_update_refuses_asset_name_with_path_traversal(client, monkeypatch):
    escaped = "../quran-setup.exe" if sys.platform == "win32" else "../../tmp/evil.AppImage"
    monkeypatch.setattr(
        backend, "_releases",
        lambda force=False: ([_fake_release("v9.9.9", "sha256:00" * 32, name=escaped)], None),
    )
    r = client.post("/api/update", json={"tag": "v9.9.9"})
    assert r.status_code == 400
    assert "Unsafe installer file name" in r.get_json()["error"]
    with backend._update_lock:
        assert backend._update_state["state"] != "downloading"


def test_update_refuses_asset_name_with_wrong_extension(client, monkeypatch):
    monkeypatch.setattr(
        backend, "_releases",
        lambda force=False: ([_fake_release("v9.9.9", "sha256:00" * 32, name="quran.exe" if sys.platform != "win32" else "quran.AppImage")], None),
    )
    r = client.post("/api/update", json={"tag": "v9.9.9"})
    assert r.status_code == 400
    assert "Unexpected installer file type" in r.get_json()["error"]


def test_update_refuses_foreign_download_url(client, monkeypatch):
    rel = _fake_release("v9.9.9", "sha256:00" * 32)
    rel["asset"]["url"] = "https://evil.example/payload" + (
        ".exe" if sys.platform == "win32" else ".dmg" if sys.platform == "darwin" else ".AppImage"
    )
    monkeypatch.setattr(backend, "_releases", lambda force=False: ([rel], None))
    r = client.post("/api/update", json={"tag": "v9.9.9"})
    assert r.status_code == 400
    assert "not from this app's releases" in r.get_json()["error"]


def test_run_update_refuses_unsafe_inputs_without_writing(client):
    name = _fake_asset_name()
    backend._run_update("v9.9.9", backend._update_download_url("v9.9.9", name), "../evil" + name, 1)
    assert backend._update_state["state"] == "error"
    assert "unsafe installer" in backend._update_state["error"]
    backend._run_update("v9.9.9", "https://evil.example/x", name, 1)
    assert backend._update_state["state"] == "error"
    assert "unsafe installer" in backend._update_state["error"]
    with backend._update_lock:
        backend._update_state["state"] = "idle"


def _write_catalog(tmp_path, entries):
    catalog = tmp_path / "catalog"
    (catalog / "audio").mkdir(parents=True)
    (catalog / "covers").mkdir(parents=True)
    (catalog / "index.json").write_text(
        '{"version": 1, "nasheeds": ' + json.dumps(entries) + "}", encoding="utf-8"
    )
    return str(catalog)


def test_provided_passes_lyrics_through(client, monkeypatch, tmp_path):
    entries = [
        {
            "id": "with-lyrics",
            "title": "With Lyrics",
            "munshid": "Munshid",
            "cover": "covers/with-lyrics.jpg",
            "audio": "audio/with-lyrics.mp3",
            "lyrics": {"ar": " نص عربي ", "en": "English text", "junk": "ignored"},
        },
        {
            "id": "no-lyrics",
            "title": "No Lyrics",
            "munshid": "Munshid",
            "cover": "covers/no-lyrics.jpg",
            "audio": "audio/no-lyrics.mp3",
            "lyrics": {"ar": "   ", "en": 42},
        },
    ]
    monkeypatch.setattr(backend, "_PROVIDED_LOCAL_DIR", _write_catalog(tmp_path, entries))
    songs = client.get("/api/provided").get_json()
    assert songs[0]["lyrics"] == {"ar": "نص عربي", "en": "English text"}
    assert "lyrics" not in songs[1]


def test_provided_lyrics_are_capped(client, monkeypatch, tmp_path):
    entries = [
        {
            "id": "long-lyrics",
            "title": "Long",
            "munshid": "Munshid",
            "cover": "covers/long-lyrics.jpg",
            "audio": "audio/long-lyrics.mp3",
            "lyrics": {"ar": "x" * 50000, "en": "y" * 50000},
        }
    ]
    monkeypatch.setattr(backend, "_PROVIDED_LOCAL_DIR", _write_catalog(tmp_path, entries))
    songs = client.get("/api/provided").get_json()
    assert len(songs[0]["lyrics"]["ar"]) == 20000
    assert len(songs[0]["lyrics"]["en"]) == 20000
