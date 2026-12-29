import { build } from "esbuild";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

function parseTarget(argv) {
  for (const arg of argv) {
    if (arg.startsWith("--target=")) {
      const val = arg.slice("--target=".length);
      if (val === "firefox" || val === "chrome") {
        return val;
      }
      throw new Error(`Unsupported build target "${val}". Use --target=firefox or --target=chrome.`);
    }
  }
  return "firefox";
}

function buildChromeManifest(baseManifest) {
  const { browser_specific_settings: _gecko, ...rest } = baseManifest;
  return {
    ...rest,
    icons: {
      "48": "icons/icon-48.png",
      "128": "icons/icon-128.png"
    },
    content_security_policy: {
      extension_pages: "script-src 'self'; object-src 'self'"
    },
    background: {
      service_worker: "background.js"
    },
    action: {
      ...baseManifest.action,
      default_icon: {
        "48": "icons/icon-48.png",
        "128": "icons/icon-128.png"
      }
    }
  };
}

const target = parseTarget(process.argv.slice(2));
const root = resolve(import.meta.dirname);
const outDirName = target === "chrome" ? "dist-chrome" : "dist";
const distDir = resolve(root, outDirName);

rmSync(distDir, { recursive: true, force: true });
mkdirSync(distDir, { recursive: true });

await build({
  entryPoints: {
    background: resolve(root, "src/background/index.ts"),
    content: resolve(root, "src/content/index.ts"),
    popup: resolve(root, "src/popup/index.ts"),
    setup: resolve(root, "src/setup/index.ts"),
    "early-inject": resolve(root, "src/content/early-inject.ts"),
    "hls-hook": resolve(root, "src/page/hls-hook.ts")
  },
  outdir: distDir,
  bundle: true,
  format: "iife",
  target: target === "chrome" ? ["chrome114"] : ["firefox115"],
  sourcemap: false,
  minify: false
});

const rawManifest = JSON.parse(readFileSync(resolve(root, "public/manifest.json"), "utf8"));
const finalManifest = target === "chrome" ? buildChromeManifest(rawManifest) : rawManifest;
writeFileSync(resolve(distDir, "manifest.json"), `${JSON.stringify(finalManifest, null, 2)}\n`);

for (const asset of ["content.css", "popup.html", "popup.css", "setup.html", "setup.css"]) {
  cpSync(resolve(root, "public", asset), resolve(distDir, asset));
}
cpSync(resolve(root, "public/icons"), resolve(distDir, "icons"), { recursive: true });

console.log(
  `Built ${target === "chrome" ? "Chromium MV3" : "Firefox MV3"} extension into ${outDirName}/`
);
