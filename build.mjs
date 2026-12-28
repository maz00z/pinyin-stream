import { build } from "esbuild";
import { cpSync, mkdirSync, rmSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname);
const distDir = resolve(root, "dist");

rmSync(distDir, { recursive: true, force: true });
mkdirSync(distDir, { recursive: true });

await build({
  entryPoints: {
    background: resolve(root, "src/background/index.ts"),
    content: resolve(root, "src/content/index.ts"),
    popup: resolve(root, "src/popup/index.ts"),
    "early-inject": resolve(root, "src/content/early-inject.ts"),
    "hls-hook": resolve(root, "src/page/hls-hook.ts")
  },
  outdir: distDir,
  bundle: true,
  format: "iife",
  target: ["firefox115"],
  sourcemap: false,
  minify: false
});

for (const asset of ["manifest.json", "content.css", "popup.html", "popup.css"]) {
  cpSync(resolve(root, "public", asset), resolve(distDir, asset));
}
cpSync(resolve(root, "public/icons"), resolve(distDir, "icons"), { recursive: true });

console.log("Built Firefox extension into dist/");
