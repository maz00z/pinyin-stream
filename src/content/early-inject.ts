import { webext } from "../core/webext";

const script = document.createElement("script");
script.src = webext.runtime.getURL("hls-hook.js");
script.async = false;
script.addEventListener("load", () => {
  script.remove();
});
const mount = document.head ?? document.documentElement;
if (mount) {
  mount.appendChild(script);
}
