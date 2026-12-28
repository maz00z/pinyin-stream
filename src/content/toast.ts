export type ToastTone = "info" | "warn" | "ok";

export interface ToastAction {
  readonly label: string;
  readonly primary?: boolean;
  readonly onClick: () => void;
}

export interface ToastOptions {
  readonly id?: string;
  readonly text: string;
  readonly tone?: ToastTone;
  readonly durationMs?: number;
  readonly actions?: readonly ToastAction[];
}

const HOST_ID = "kkx-toast-host";

export class ToastManager {
  private readonly timers = new Map<string, number>();

  private ensureHost(): HTMLElement {
    const existing = document.getElementById(HOST_ID);
    if (existing) {
      return existing;
    }
    const host = document.createElement("div");
    host.id = HOST_ID;
    host.className = "kkx-toast-host";
    document.body.appendChild(host);
    return host;
  }

  public show(options: ToastOptions): string {
    const id = options.id ?? `toast-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    this.dismiss(id);

    const host = this.ensureHost();
    const card = document.createElement("div");
    card.className = "kkx-toast";
    card.dataset["toastId"] = id;
    card.dataset["tone"] = options.tone ?? "info";

    const dot = document.createElement("span");
    dot.className = "kkx-toast-accent";
    card.appendChild(dot);

    const textSpan = document.createElement("span");
    textSpan.textContent = options.text;
    card.appendChild(textSpan);

    if (options.actions && options.actions.length > 0) {
      const actionsWrap = document.createElement("div");
      actionsWrap.className = "kkx-toast-actions";
      for (const action of options.actions) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "kkx-toast-btn";
        btn.textContent = action.label;
        if (action.primary) {
          btn.dataset["primary"] = "true";
        }
        btn.addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          this.dismiss(id);
          action.onClick();
        });
        actionsWrap.appendChild(btn);
      }
      card.appendChild(actionsWrap);
    }

    host.appendChild(card);

    if (options.durationMs !== undefined && options.durationMs > 0) {
      const timerId = window.setTimeout(() => {
        this.dismiss(id);
      }, options.durationMs);
      this.timers.set(id, timerId);
    }

    return id;
  }

  public dismiss(id: string): void {
    const timer = this.timers.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      this.timers.delete(id);
    }
    const host = document.getElementById(HOST_ID);
    const node = host?.querySelector<HTMLElement>(`[data-toast-id="${CSS.escape(id)}"]`);
    node?.remove();
  }
}
