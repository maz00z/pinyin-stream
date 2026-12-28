const script = document.createElement("script");
script.src = browser.runtime.getURL("hls-hook.js");
script.async = false;
script.addEventListener("load", () => {
  script.remove();
});
(document.head ?? document.documentElement).appendChild(script);
