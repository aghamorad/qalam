"""Offline release / storage acceptance. Use only disposable fake downloads and homes."""
import hashlib
import io
import json
import plistlib
import sys
from pathlib import Path
import pytest
from persian_ebook import paths, updates as u, ketab_engine as k

class Reply(io.BytesIO):
    status = 200
    def __init__(self, body):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body))}

def info(tag="v0.4.0", name=None):
    name = name or f"Qalam-{tag}-macos-arm64.zip"
    prefix = f"{u.RELEASES}/download/{tag}/"
    kwargs = {"asset_sha256": hashlib.sha256(b"fixture").hexdigest()} if "asset_sha256" in u.ReleaseInfo.__dataclass_fields__ else {}
    return u.ReleaseInfo(tag[1:], tag, name, prefix+name, prefix+"SHA256SUMS.txt", **kwargs)

def mock_files(mp, release, actual=b"fixture", expected=b"fixture"):
    by_url = {release.asset_url: actual, release.checksum_url:
              f"{hashlib.sha256(expected).hexdigest()}  {release.asset_name}\n".encode()}
    def fetch(url, **kw):
        assert url in by_url
        return Reply(by_url[url])
    mp.setattr(u, "_request", fetch)

@pytest.fixture(autouse=True)
def isolated_arch(monkeypatch):
    monkeypatch.setattr("platform.machine", lambda:"arm64")

@pytest.mark.parametrize("release", ["v1.0rc1","v0.4.0-beta.9","v0.4.0+local","banana5.1"])
def test_nonstable_not_newer(release):
    assert not u.is_newer(release,"0.3.2")

def test_catalog_is_platform_specific(monkeypatch):
    monkeypatch.setattr("platform.machine", lambda:"arm64")
    release = info()
    def fetch(url, **kw):
        return Reply(json.dumps({"tag_name":release.tag, "assets":[
            {"name":"Qalam-v0.4.0-windows.zip","browser_download_url":f"{u.RELEASES}/download/v0.4.0/Qalam-v0.4.0-windows.zip"},
            {"name":"SHA256SUMS.txt","browser_download_url":release.checksum_url}]}).encode())
    monkeypatch.setattr(u,"_request",fetch)
    assert not (getattr(u.fetch_latest_release(), "asset_url", ""))

@pytest.mark.parametrize("field", ["draft","prerelease"])
def test_preview_is_not_stable(monkeypatch,field):
    release = info()
    monkeypatch.setattr(u,"_request",lambda *a,**kw:Reply(json.dumps(
        {"tag_name":release.tag,field:True,"assets":[]}).encode()))
    assert u.fetch_latest_release() is None

def test_release_page_is_pinned_to_exact_repo_and_tag():
    assert u.release_page(info()) == f"{u.RELEASES}/tag/v0.4.0"
    with pytest.raises(u.UpdateError): u.release_page(info("v0.4.0-beta"))

def test_same_host_other_repo_is_not_our_release(tmp_path,monkeypatch):
    r = info(); r = u.ReleaseInfo(r.version,r.tag,r.asset_name,
        r.asset_url.replace(u.REPO,"elsewhere/Qalam"),r.checksum_url)
    mock_files(monkeypatch,r)
    with pytest.raises(u.UpdateError): u.download_and_verify(r,tmp_path)

def test_conflicting_checksum_rows_rejected():
    with pytest.raises(u.UpdateError): u.parse_checksums("a"*64+"  a.zip\n"+"b"*64+"  a.zip\n")

def test_verified_download_is_exact(tmp_path,monkeypatch):
    r=info(); mock_files(monkeypatch,r)
    assert u.download_and_verify(r,tmp_path).read_bytes() == b"fixture"

def test_bad_download_leaves_no_partial_or_replacement(tmp_path,monkeypatch):
    r=info(); mock_files(monkeypatch,r,actual=b"damaged")
    with pytest.raises(u.UpdateError): u.download_and_verify(r,tmp_path)
    assert list(tmp_path.iterdir()) == []
    old=tmp_path/r.asset_name;old.write_bytes(b"already here")
    with pytest.raises(u.UpdateError): u.download_and_verify(r,tmp_path)
    assert old.read_bytes()==b"already here"

def test_unsigned_build_not_self_replaced(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,"platform","darwin")
    bundle = tmp_path/"Qalam.app";bundle.mkdir()
    assert not u.can_self_replace(bundle)

@pytest.fixture
def home(tmp_path,monkeypatch):
    monkeypatch.setattr(Path,"home",lambda:tmp_path)
    data =tmp_path/"Library"/"Application Support"/"Qalam"
    monkeypatch.setenv("QALAM_DATA_DIR",str(data));data.mkdir(parents=True)
    return data

def test_whole_data_size_and_user_neighbor_survives(home):
    original=home/"original.pdf";original.write_bytes(b"user input")
    paths.JsonSettings().setValue("format","epub")
    assert paths.storage_report()["total_bytes"] >= original.stat().st_size + paths.settings_path().stat().st_size
    paths.clear_app_data(include_legacy=False)
    assert original.read_bytes()==b"user input"
    assert not paths.settings_path().exists()

def test_model_cleanup_does_not_follow_external_alias(home,tmp_path):
    other=tmp_path/"other";model=other/"ketab-ocr";model.mkdir(parents=True)
    (model/"note").write_bytes(b"preserve")
    (home/"models").symlink_to(other,target_is_directory=True)
    with pytest.raises((ValueError,RuntimeError,OSError)):paths.clear_model_cache()
    assert (model/"note").read_bytes()==b"preserve"

def test_unrelated_app_with_same_display_name_skipped(home,monkeypatch):
    monkeypatch.setattr(sys,"platform","darwin")
    impostor=Path.home()/"Applications"/"Qalam.app"; c=impostor/"Contents";c.mkdir(parents=True)
    (c/"Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier":"org.other.qalam"}))
    # Substitute a disposable system Applications location too.
    monkeypatch.setattr(paths,"SYSTEM_APPLICATIONS",home.parent/"fakesys",raising=False)
    assert impostor not in paths.uninstall_paths(include_app=True)
    assert impostor not in [p for p,_ in paths.clear_app_data(include_app=True,dry_run=True)]
    assert impostor.exists()

def test_arbitrary_data_override_cannot_be_trashed(monkeypatch,tmp_path):
    unrelated=tmp_path/"books";unrelated.mkdir();(unrelated/"novel").write_bytes(b"keep")
    monkeypatch.setenv("QALAM_DATA_DIR",str(unrelated));monkeypatch.setattr(Path,"home",lambda:tmp_path)
    with pytest.raises((ValueError,RuntimeError)):paths.clear_app_data(include_legacy=False)
    assert (unrelated/"novel").read_bytes()==b"keep"

def test_one_byte_models_are_not_ready(home):
    for name,_ in k.MODEL_FILES:
        p=k.model_dir()/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(b"x")
    assert not k.models_status()["ready"]

def test_model_install_checks_pin_and_bytes_before_publish(home,monkeypatch):
    model=b"offline-test-model"; rel="models/v7.onnx"
    monkeypatch.setattr(k,"MODEL_FILES",((rel,"test model"),))
    monkeypatch.setattr(k,"MODEL_ETAGS",{rel:hashlib.sha256(model).hexdigest()},raising=False)
    calls=[];payload=[b"bad"]
    urls=[]
    def fetch(*, repo_id, filename, revision, local_dir, **kwargs):
        calls.append((repo_id,revision,kwargs))
        p=Path(local_dir)/filename;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(payload[0]);return str(p)
    # Also intercept the baseline Hub SDK; no test ever needs network.
    monkeypatch.setattr("huggingface_hub.hf_hub_download",fetch)
    class Opener:
        def open(self,req,timeout):
            assert not req.has_header("Authorization")
            urls.append(req.full_url)
            return Reply(payload[0])
    monkeypatch.setattr("urllib.request.build_opener",lambda *a:Opener())
    with pytest.raises(RuntimeError): k.ensure_models()
    assert not (k.model_dir()/rel).exists()
    payload[0]=model;root=k.ensure_models()
    assert (root/rel).read_bytes()==model and k.models_status()["ready"]
    assert urls[-1]==f"https://huggingface.co/iw4p/ketab-ocr/resolve/{k.MODEL_COMMIT}/{rel}"
    assert len(k.MODEL_COMMIT)==40
    k.ensure_models();assert len(urls)==2


def test_pinned_review_rejects_replaced_archive_and_manifest(tmp_path,monkeypatch):
    r=info();mock_files(monkeypatch,r,actual=b"new bytes",expected=b"new bytes")
    with pytest.raises(u.UpdateError): u.download_and_verify(r,tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_catalog_digest_survives_review(monkeypatch):
    r=info()
    monkeypatch.setattr(u, "_request", lambda *a, **kw: Reply(json.dumps({"tag_name": r.tag,
        "assets": [{"name":r.asset_name,"browser_download_url":r.asset_url,"digest":"sha256:"+r.asset_sha256},
                   {"name":"SHA256SUMS.txt","browser_download_url":r.checksum_url}]}).encode()))
    assert u.fetch_latest_release() == r


def test_interrupted_verified_download_removes_private_partial(tmp_path,monkeypatch):
    r=info();mock_files(monkeypatch,r)
    def cancel(f,m):
        if f>0.15: raise InterruptedError()
    with pytest.raises(InterruptedError): u.download_and_verify(r,tmp_path,progress=cancel)
    assert not list(tmp_path.iterdir())


def test_legacy_config_git_blob_checks_exact_bytes(home,monkeypatch):
    rel="config.json";body=b'{"model":"synthetic"}'
    digest=hashlib.sha1(b"blob "+str(len(body)).encode()+b"\0"+body).hexdigest()
    monkeypatch.setattr(k,"MODEL_FILES",((rel,"config"),))
    monkeypatch.setattr(k,"MODEL_ETAGS",{rel:digest},raising=False)
    root=k.model_dir();root.mkdir(parents=True)
    (root/rel).write_bytes(body)
    assert k.require_models()==root
    (root/rel).write_bytes(b"X"*len(body))
    with pytest.raises(RuntimeError,match="--download-models"):k.require_models()


def test_never_use_cross_publisher_redirect():
    origin=f"{u.RELEASES}/download/v0.4.0/Qalam-v0.4.0-macos-arm64.zip"
    assert u._allowed_hop(origin,"https://release-assets.githubusercontent.com/asset?token=fake")
    with pytest.raises(u.UpdateError): u._allowed_hop(origin,"https://github.com/unrelated/project")
    with pytest.raises(u.UpdateError): u._allowed_hop(u.RELEASES+"/latest","https://github.com/elsewhere/Qalam/releases/tag/v0.4.0")

def test_temp_cleanup_preserves_replaced_work_directory(home):
    live=k.make_work_dir();gone=live.with_name("original-temp")
    live.rename(gone);live.mkdir();note=live/"later";note.write_bytes(b"retain")
    with pytest.raises(ValueError):k.cleanup_temp(live)
    assert note.read_bytes()==b"retain" and gone.exists()


def test_shell_uninstaller_and_python_agree(tmp_path,monkeypatch):
    import os, subprocess
    data=tmp_path/"Qalam";data.mkdir()
    original=data/"my manuscript.md";original.write_bytes(b"untouched")
    (data/"settings.json").write_bytes(b"{}")
    script=Path(__file__).resolve().parents[1]/"tools"/"uninstall.sh"
    env=dict(os.environ, HOME=str(tmp_path), QALAM_DATA_DIR=str(data), PATH=str(Path(sys.executable).parent)+":"+os.environ["PATH"])
    def run(*args):
        return subprocess.run(["sh",str(script),*args],env=env,text=True,capture_output=True,check=True)
    assert "settings.json" in run("--dry-run").stdout and (data/"settings.json").exists()
    assert "settings.json" in run().stdout and original.read_bytes()==b"untouched"
    receipts=list((tmp_path/".Trash").glob("*/Restore location.json"))
    assert len(receipts)==1 and json.loads(receipts[0].read_text())["original"]==str(data/"settings.json")
    assert not (data/"settings.json").exists()


def test_release_workflow_cannot_clobber_public_assets():
    text=(Path(__file__).resolve().parents[1]/".github/workflows/release-app.yml").read_text()
    assert "--clobber" not in text and "  push:" not in text
    assert "--verify-tag --draft" in text and "stapler validate" in text
    assert "codesign --verify" in text and "QALAM_APPLE_TEAM_ID" in text


def test_existing_bad_model_is_not_overwritten_or_requested(home,monkeypatch):
    rel="models/v7.onnx";root=k.model_dir();p=root/rel;p.parent.mkdir(parents=True);p.write_bytes(b"custom legacy")
    monkeypatch.setattr(k,"MODEL_FILES",((rel,"model"),));monkeypatch.setattr(k,"MODEL_ETAGS",{rel:"0"*64})
    monkeypatch.setattr(k,"_download_model",lambda *a:pytest.fail("unexpected download"))
    with pytest.raises(RuntimeError,match="Nothing replaced"): k.ensure_models()
    assert p.read_bytes()==b"custom legacy"


def test_recovery_is_no_clobber_if_destination_arrives_mid_download(home,monkeypatch):
    rel="models/v7.onnx";expected=b"good";target=k.model_dir()/rel
    monkeypatch.setattr(k,"MODEL_FILES",((rel,"model"),))
    monkeypatch.setattr(k,"MODEL_ETAGS",{rel:hashlib.sha256(expected).hexdigest()})
    def receive(_rel,output):
        output.write_bytes(expected);target.write_bytes(b"arrived")
    monkeypatch.setattr(k,"_download_model",receive)
    with pytest.raises(RuntimeError,match="changed during download"):k.ensure_models()
    assert target.read_bytes()==b"arrived"


def test_rate_limited_api_fallback_still_pins_fetched_digest(monkeypatch):
    import urllib.error
    r=info()
    class Landing(Reply):
        def geturl(self):
            return f"{u.RELEASES}/tag/{r.tag}"
    def transport(url,**kw):
        if url==u.LATEST_API:raise urllib.error.HTTPError(url,429,"Later",{},None)
        if url==u.RELEASES+"/latest":
            assert kw.get("method")=="HEAD";return Landing(b"")
        assert url==r.checksum_url
        return Reply((r.asset_sha256+"  "+r.asset_name+"\n").encode())
    monkeypatch.setattr(u,"_request",transport)
    assert u.fetch_latest_release()==r


def test_model_alias_is_not_opened_for_writes(home,tmp_path,monkeypatch):
    outside=tmp_path/"original collection";outside.mkdir();sentinel=outside/"book";sentinel.write_text("unchanged")
    (home/"models").symlink_to(outside,target_is_directory=True)
    monkeypatch.setattr(k,"_download_model",lambda *a:pytest.fail("unexpected download"))
    with pytest.raises(ValueError):k.ensure_models()
    assert [p.name for p in outside.iterdir()]==["book"]
