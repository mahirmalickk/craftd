"""A stand-in for Mojang's download servers (piston-meta, piston-data, libraries, resources), for offline tests.

Shapes follow the real version_manifest_v2.json, version JSONs and asset indexes.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

RUNTIME_INDEX = ("https://launchermeta.mojang.com/v1/products/java-runtime/"
                 "2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json")
PLATFORMS = ["gamecore", "linux", "linux-i386", "mac-os", "mac-os-arm64", "windows-arm64", "windows-x64", "windows-x86"]


def zip_of(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


# 26.x-style arguments (shortened), with the rule kinds real version JSONs use
MODERN_ARGUMENTS = {
    "game": ["--username", "${auth_player_name}", "--version", "${version_name}", "--gameDir", "${game_directory}",
             "--assetsDir", "${assets_root}", "--assetIndex", "${assets_index_name}", "--uuid", "${auth_uuid}",
             "--accessToken", "${auth_access_token}", "--clientId", "${clientid}", "--xuid", "${auth_xuid}",
             "--versionType", "${version_type}",
             {"rules": [{"action": "allow", "features": {"is_demo_user": True}}], "value": "--demo"},
             {"rules": [{"action": "allow", "features": {"has_custom_resolution": True}}],
              "value": ["--width", "${resolution_width}", "--height", "${resolution_height}"]},
             {"rules": [{"action": "allow", "features": {"has_quick_plays_support": True}}],
              "value": ["--quickPlayPath", "${quickPlayPath}"]}],
    "jvm": [{"rules": [{"action": "allow"}], "value": ["-Xms2G", "-Xmx4G"]},
            {"rules": [{"action": "allow", "os": {"name": "osx"}}, {"action": "allow", "os": {"name": "linux"}},
                       {"action": "allow", "os": {"name": "windows", "versionRange": {"min": "10.0.17134"}}}],
             "value": "-XX:+UseZGC"},
            {"rules": [{"action": "allow", "os": {"name": "windows", "versionRange": {"max": "10.0.17134"}}}],
             "value": ["-XX:+UnlockExperimentalVMOptions", "-XX:+UseG1GC"]},
            {"rules": [{"action": "allow", "os": {"name": "osx"}}], "value": ["-XstartOnFirstThread"]},
            {"rules": [{"action": "allow", "os": {"arch": "x86"}}], "value": ["-Xss1M"]},
            "-Djava.library.path=${natives_directory}/java",
            "-Dorg.lwjgl.system.SharedLibraryExtractPath=${natives_directory}/lwjgl",
            "-Dminecraft.launcher.brand=${launcher_name}", "-Dminecraft.launcher.version=${launcher_version}",
            "-cp", "${classpath}"],
}
OLD_ARGUMENTS = ("--username ${auth_player_name} --version ${version_name} --gameDir ${game_directory} "
                 "--assetsDir ${game_assets} --assetIndex ${assets_index_name} --uuid ${auth_uuid} "
                 "--accessToken ${auth_access_token} --userProperties ${user_properties} --userType ${user_type}")


def sha1(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


class FakeResponse:
    def __init__(self, status: int, body: bytes = b""):
        self.status_code, self.body = status, body
        self.content = body

    def json(self):
        return json.loads(self.body)

    def iter_content(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeMojang:
    def __init__(self):
        self.headers = {}
        self.files: dict[str, bytes] = {}  # url -> bytes
        self.calls: list[str] = []
        self.corrupt: set[str] = set()  # urls that serve the wrong bytes
        self.versions = []
        self.assets = {f"minecraft/sounds/{n}.ogg": f"sound-{n}".encode() for n in ("a", "b", "c")}
        self.assets["minecraft/lang/en_us.json"] = b'{"hello": "world"}'
        idx = {"objects": {k: {"hash": sha1(v), "size": len(v)} for k, v in self.assets.items()}}
        for v in self.assets.values():
            self.files[f"https://resources.download.minecraft.net/{sha1(v)[:2]}/{sha1(v)}"] = v
        self.index_bytes = json.dumps(idx).encode()
        self.files["https://piston-meta.mojang.com/v1/packages/idx/17.json"] = self.index_bytes
        self.add_version("26.3", modern=True)
        self.add_version("1.21.1", modern=True)
        self.add_version("1.12.2", modern=False)
        self.runtimes: dict[str, dict] = {}
        self.add_java("java-runtime-delta", "21.0.13")
        self.add_java("jre-legacy", "8u51")
        self.add_fabric("26.3", ["0.17.3", "0.17.2"], stable={"0.17.2"})
        self.add_quilt("26.3", ["0.30.0-beta.2"])
        self.add_neoforge("26.3", "26.3.0.17", flags=["--install-client"])  # tests the other spelling
        self.add_forge("26.3", "63.0.4", flags=["--installClient"])

    def _installer(self, url: str, version_id: str, mc: str, main: str, libs: dict[str, str], flags) -> None:
        """A NeoForge/Forge installer: install_profile.json, plus what the fake java "installs" from it."""
        files = {f"libraries/{maven}": f"jar:{maven}" for maven in libs.values()}
        version_json = {
            "id": version_id, "inheritsFrom": mc, "type": "release", "mainClass": main,
            "arguments": {"game": ["--fml.mcVersion", mc, "--launchTarget", "forgeclient"],
                          "jvm": ["-DignoreList=client-extra,${version_name}.jar",
                                  "-DlibraryDirectory=${library_directory}"]},
            "libraries": [{"name": name, "downloads": {"artifact": {"path": path, "url": "", "sha1": "",
                                                                     "size": 0}}} for name, path in libs.items()]}
        files[f"versions/{version_id}/{version_id}.json"] = json.dumps(version_json)
        jar = zip_of({"install_profile.json": json.dumps({"spec": 1, "version": version_id, "minecraft": mc}),
                      "fake-install.json": json.dumps({"flags": list(flags), "files": files})})
        self.files[url] = jar
        self.files[url + ".sha1"] = (sha1(jar) + "\n").encode()

    def add_neoforge(self, mc: str, build: str, flags=("--installClient",)) -> None:
        self._installer(
            f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{build}/neoforge-{build}-installer.jar",
            f"neoforge-{build}", mc, "net.neoforged.fml.startup.Client",
            {f"net.neoforged:neoforge:{build}:client":
             f"net/neoforged/neoforge/{build}/neoforge-{build}-client.jar",
             "net.neoforged.fancymodloader:loader:10.0.1":
             "net/neoforged/fancymodloader/loader/10.0.1/loader-10.0.1.jar"}, flags)

    def add_forge(self, mc: str, build: str, flags=("--installClient",)) -> None:
        self._installer(
            f"https://maven.minecraftforge.net/net/minecraftforge/forge/{mc}-{build}/forge-{mc}-{build}-installer.jar",
            f"{mc}-forge-{build}", mc, "net.minecraftforge.bootstrap.ForgeBootstrap",
            {f"net.minecraftforge:forge:{mc}-{build}:client":
             f"net/minecraftforge/forge/{mc}-{build}/forge-{mc}-{build}-client.jar"}, flags)

    def add_old_forge(self, mc: str, build: str, slug: str | None = None, new_style: bool = False,
                      corrupt: bool = False) -> None:
        """Forge for 1.12.2 and older, shaped like the real installers: "versionInfo" with Forge's jar inside, or (1.12.2
        builds 2851 and up) a version.json and a maven folder."""
        forge = "https://maven.minecraftforge.net/"
        slug = slug or f"{mc}-{build}"
        coords = f"net.minecraftforge:forge:{slug}"
        jar = f"forge-universal:{slug}".encode()
        args = ("--username ${auth_player_name} --version ${version_name} --gameDir ${game_directory} --assetsDir "
                "${assets_root} --assetIndex ${assets_index_name} --uuid ${auth_uuid} --accessToken ${auth_access_token} "
                "--userType ${user_type} --tweakClass net.minecraftforge.fml.common.launcher.FMLTweaker")
        info = {"id": f"{mc}-forge{slug}", "type": "release", "minecraftArguments": args, "inheritsFrom": mc, "jar": mc,
                "mainClass": "net.minecraft.launchwrapper.Launch", "logging": {}}
        rel = f"net/minecraftforge/forge/{slug}/forge-{slug}.jar"
        wrapper = self._maven_jar("https://libraries.minecraft.net/", "net.minecraft:launchwrapper:1.12", sidecar=True)
        akka = self._maven_jar(forge, "com.typesafe.akka:akka-actor_2.11:2.3.3", sidecar=False)
        self._maven_jar(forge, "org.scala-lang.plugins:scala-continuations-library_2.11:1.0.2", sidecar=False)
        if new_style:
            def lib(name, info_, repo):
                return {"name": name, "downloads": {"artifact": {
                    "path": info_["rel"], "url": repo + info_["rel"], "sha1": info_["sha1"], "size": info_["size"]}}}
            info["libraries"] = [
                {"name": coords, "downloads": {"artifact": {"path": rel, "url": "", "size": len(jar),
                                                            "sha1": "0" * 40 if corrupt else sha1(jar)}}},
                lib("net.minecraft:launchwrapper:1.12", wrapper, "https://libraries.minecraft.net/"),
                lib("com.typesafe.akka:akka-actor_2.11:2.3.3", akka, forge)]
            files = {"install_profile.json": json.dumps({
                "spec": 0, "version": info["id"], "json": "/version.json", "path": coords, "minecraft": mc, "data": {},
                "processors": [], "libraries": []}), "version.json": json.dumps(info), "maven/" + rel: jar}
        else:
            info["libraries"] = [
                {"name": coords, "url": "http://files.minecraftforge.net/maven/"},  # its old address
                {"name": "net.minecraft:launchwrapper:1.12", "serverreq": True},
                {"name": "org.jline:jline:3.5.1", "url": forge, "checksums": ["1" * 40], "serverreq": True, "clientreq": False},
                {"name": "com.typesafe.akka:akka-actor_2.11:2.3.3", "url": forge, "checksums": [akka["sha1"], "2" * 40],
                 "serverreq": True, "clientreq": True},
                {"name": "org.scala-lang.plugins:scala-continuations-library_2.11:1.0.2", "url": forge, "clientreq": True},
                {"name": "com.mojang:brigadier:1.0", "serverreq": True}]  # Minecraft has this very one already
            files = {"install_profile.json": json.dumps({
                "install": {"path": coords, "filePath": f"forge-{slug}-universal.jar", "minecraft": mc, "target": info["id"]},
                "versionInfo": info}), f"forge-{slug}-universal.jar": jar}
        installer = zip_of(files)
        url = f"{forge}net/minecraftforge/forge/{slug}/forge-{slug}-installer.jar"
        self.files[url] = installer
        self.files[url + ".sha1"] = sha1(installer).encode()

    def _maven_jar(self, repo: str, name: str, sidecar: bool) -> dict:
        """A library in a Maven repository; with a .sha1 file next to it, like real ones have."""
        group, artifact, version = name.split(":")[:3]
        rel = "/".join(group.split(".") + [artifact, version, f"{artifact}-{version}.jar"])
        data = f"jar:{name}".encode()
        self.files[repo + rel] = data
        if sidecar:
            self.files[repo + rel + ".sha1"] = (sha1(data) + "  " + rel.split("/")[-1] + "\n").encode()
        return {"rel": rel, "sha1": sha1(data), "size": len(data)}

    def add_fabric(self, mc: str, builds: list[str], stable=()) -> None:
        fabric = "https://maven.fabricmc.net/"
        self.files[f"https://meta.fabricmc.net/v2/versions/loader/{mc}"] = json.dumps(
            [{"loader": {"version": b, "stable": b in stable}, "intermediary": {"maven": f"net.fabricmc:intermediary:{mc}"}}
             for b in builds]).encode()
        for b in builds:
            libs = []
            for name, hashed in [("org.ow2.asm:asm:9.10.1", True), ("net.fabricmc:sponge-mixin:0.16.5+mixin.0.8.7", True),
                                 (f"net.fabricmc:intermediary:{mc}", False), (f"net.fabricmc:fabric-loader:{b}", False)]:
                info = self._maven_jar(fabric, name, sidecar=True)
                lib = {"name": name, "url": fabric}
                if hashed:  # Fabric lists hashes for most libraries, not for Intermediary and the loader
                    lib.update(sha1=info["sha1"], size=info["size"])
                libs.append(lib)
            self.files[f"https://meta.fabricmc.net/v2/versions/loader/{mc}/{b}/profile/json"] = json.dumps({
                "id": f"fabric-loader-{b}-{mc}", "inheritsFrom": mc, "type": "release",
                "mainClass": "net.fabricmc.loader.impl.launch.knot.KnotClient",
                "arguments": {"game": [], "jvm": ["-XX:+UnlockDiagnosticVMOptions", "-XX:-UseBASE64Intrinsics",
                                                  "-DFabricMcEmu= net.minecraft.client.main.Main "]},
                "libraries": libs}).encode()

    def add_quilt(self, mc: str, builds: list[str]) -> None:
        quilt, fabric = "https://maven.quiltmc.org/repository/release/", "https://maven.fabricmc.net/"
        self.files[f"https://meta.quiltmc.org/v3/versions/loader/{mc}"] = json.dumps(
            [{"loader": {"version": b}, "hashed": {"maven": f"org.quiltmc:hashed:{mc}"}} for b in builds]).encode()
        for b in builds:
            libs = []
            for name, repo in [("org.ow2.asm:asm:9.10.1", fabric), (f"org.quiltmc:quilt-loader:{b}", quilt),
                               (f"org.quiltmc:hashed:{mc}", quilt), (f"net.fabricmc:intermediary:{mc}", fabric)]:
                self._maven_jar(repo, name, sidecar=True)
                libs.append({"name": name, "url": repo})  # Quilt lists no hashes at all
            self.files[f"https://meta.quiltmc.org/v3/versions/loader/{mc}/{b}/profile/json"] = json.dumps({
                "id": f"quilt-loader-{b}-{mc}", "inheritsFrom": mc, "type": "release",
                "mainClass": "org.quiltmc.loader.impl.launch.knot.KnotClient", "arguments": {"game": []},
                "libraries": libs}).encode()

    def add_java(self, component: str, name: str) -> None:
        """A tiny Java runtime for every platform: java for each OS layout, a library, a folder and a link."""
        files = {}
        for rel, data, exe in [("bin/java", b"#!java", True), ("bin/javaw.exe", b"MZjavaw", True),
                               ("jre.bundle/Contents/Home/bin/java", b"#!mac-java", True),
                               ("lib/modules", f"modules-{name}".encode() * 50, False)]:
            raw = self._file(f"https://piston-data.mojang.com/v1/objects/{sha1(data + rel.encode())}/{rel.split('/')[-1]}",
                             data)
            files[rel] = {"type": "file", "executable": exe, "downloads": {"raw": raw}}
        files["bin"] = {"type": "directory"}
        files["lib/legal"] = {"type": "link", "target": "../legal"}
        body = json.dumps({"files": files}).encode()
        murl = f"https://piston-meta.mojang.com/v1/packages/{sha1(body)}/manifest.json"
        self.files[murl] = body
        entry = [{"availability": {"group": 1, "progress": 100},
                  "manifest": {"sha1": sha1(body), "size": len(body), "url": murl},
                  "version": {"name": name, "released": "2026-11-30T12:00:00+00:00"}}]
        self.runtimes[component] = entry
        index = {p: dict(self.runtimes) for p in PLATFORMS}
        self.files[RUNTIME_INDEX] = json.dumps(index).encode()

    def _file(self, url: str, data: bytes) -> dict:
        self.files[url] = data
        return {"url": url, "sha1": sha1(data), "size": len(data)}

    def _lib(self, name: str, path: str, rules=None) -> dict:
        art = self._file(f"https://libraries.minecraft.net/{path}", f"jar:{path}".encode())
        lib = {"name": name, "downloads": {"artifact": {**art, "path": path}}}
        if rules:
            lib["rules"] = rules
        return lib

    def add_version(self, vid: str, modern: bool) -> None:
        client = self._file(f"https://piston-data.mojang.com/v1/objects/{vid}/client.jar", f"client-{vid}".encode())
        log_cfg = self._file("https://piston-data.mojang.com/v1/objects/log/client-1.12.xml", b"<Configuration/>")
        libs = [self._lib("com.mojang:brigadier:1.0", "com/mojang/brigadier/1.0/brigadier-1.0.jar"),
                self._lib("org.lwjgl:lwjgl:3.3.3", "org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3.jar")]
        if modern:  # 1.19+: natives are their own entries, picked by OS rules
            for osn in ("windows", "linux", "macos"):
                rule_os = "osx" if osn == "macos" else osn
                libs.append(self._lib(f"org.lwjgl:lwjgl:3.3.3:natives-{osn}",
                                      f"org/lwjgl/lwjgl/3.3.3/lwjgl-3.3.3-natives-{osn}.jar",
                                      [{"action": "allow", "os": {"name": rule_os}}]))
        else:  # older: natives as a "classifier", with ${arch} in the key
            path = "org/lwjgl/lwjgl-platform/2.9.4/lwjgl-platform-2.9.4-natives-windows.jar"
            nat = self._file(f"https://libraries.minecraft.net/{path}", zip_of(
                {"lwjgl64.dll": b"dll", "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0"}))
            lpath = "org/lwjgl/lwjgl-platform/2.9.4/lwjgl-platform-2.9.4-natives-linux.jar"
            lnat = self._file(f"https://libraries.minecraft.net/{lpath}", zip_of(
                {"liblwjgl64.so": b"so", "META-INF/MANIFEST.MF": b"Manifest-Version: 1.0"}))
            libs.append({"name": "org.lwjgl.lwjgl:lwjgl-platform:2.9.4", "natives": {
                "windows": "natives-windows", "linux": "natives-linux"}, "extract": {"exclude": ["META-INF/"]},
                "downloads": {"classifiers": {"natives-windows": {**nat, "path": path},
                                              "natives-linux": {**lnat, "path": lpath}}}})
            # a library that's only for macOS: never downloaded on Windows
            libs.append(self._lib("ca.weblite:java-objc-bridge:1.0.0", "ca/weblite/objc-bridge-1.0.0.jar",
                                  [{"action": "allow", "os": {"name": "osx"}}]))
            # and one that's for everything except macOS
            libs.append(self._lib("net.java:jinput:2.0.5", "net/java/jinput-2.0.5.jar",
                                  [{"action": "allow"}, {"action": "disallow", "os": {"name": "osx"}}]))
        details = {"id": vid, "type": "release", "mainClass": "net.minecraft.client.main.Main",
                   "assetIndex": {"id": "17", "url": "https://piston-meta.mojang.com/v1/packages/idx/17.json",
                                  "sha1": sha1(self.index_bytes), "size": len(self.index_bytes)},
                   "assets": "17", "downloads": {"client": client}, "libraries": libs,
                   "logging": {"client": {"file": {"id": "client-1.12.xml", **log_cfg}}},
                   "javaVersion": {"component": "java-runtime-delta", "majorVersion": 21 if modern else 8}}
        if modern:
            details["arguments"] = MODERN_ARGUMENTS
            details["logging"]["client"]["argument"] = "-Dlog4j.configurationFile=${path}"
        else:
            details["minecraftArguments"] = OLD_ARGUMENTS
            details["javaVersion"] = {"component": "jre-legacy", "majorVersion": 8}
        body = json.dumps(details).encode()
        url = f"https://piston-meta.mojang.com/v1/packages/{vid}/{vid}.json"
        self.files[url] = body
        self.versions = [v for v in self.versions if v["id"] != vid] + [
            {"id": vid, "type": "release", "url": url, "sha1": sha1(body), "releaseTime": "2026-01-01T00:00:00+00:00"}]

    def request(self, method, url, timeout=None, stream=False, **_kw):
        self.calls.append(url)
        if url == "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
            return FakeResponse(200, json.dumps({"latest": {"release": "26.3"}, "versions": self.versions}).encode())
        if url in self.files:
            body = self.files[url]
            return FakeResponse(200, b"garbage" + body if url in self.corrupt else body)
        return FakeResponse(404)
