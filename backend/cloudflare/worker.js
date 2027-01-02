import { DurableObject } from "cloudflare:workers";

const PORT = 8000;
const INACTIVITY_TIMEOUT_MS = 20 * 60 * 1000;
const STARTUP_ATTEMPTS = 100;
const STARTUP_DELAY_MS = 200;
const CONTAINER_ENV_KEYS = [
  "KAGGLE_API_TOKEN",
  "MIXAM_CORS_ORIGINS",
  "MIXAM_OWNER_LINK_KEY",
  "MIXAM_PUBLIC_API_ORIGIN",
  "MIXAM_TOKEN_ENCRYPTION_KEY",
  "SUPABASE_ANON_KEY",
  "SUPABASE_PUBLISHABLE_KEY",
  "SUPABASE_SECRET_KEY",
  "SUPABASE_SERVICE_ROLE_KEY",
  "SUPABASE_URL",
];

export class MixamApiContainer extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.starting = undefined;
  }

  async fetch(request) {
    this.starting ??= this.startAndWaitForPort().finally(() => {
      this.starting = undefined;
    });
    await this.starting;

    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    forwarded.headers.set(
      "x-forwarded-proto",
      new URL(request.url).protocol.slice(0, -1),
    );
    return this.ctx.container.getTcpPort(PORT).fetch(forwarded);
  }

  async startAndWaitForPort() {
    const container = this.ctx.container;
    await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);
    if (!container.running) {
      const containerEnv = Object.fromEntries(
        CONTAINER_ENV_KEYS
          .filter((key) => typeof this.env[key] === "string")
          .map((key) => [key, this.env[key]]),
      );
      containerEnv.MIXAM_DATA_DIR = "/tmp/mixam-data";
      container.start({
        image: container.images.base,
        instance: "basic",
        enableInternet: true,
        env: containerEnv,
      });
    }

    const port = container.getTcpPort(PORT);
    for (let attempt = 0; attempt < STARTUP_ATTEMPTS; attempt++) {
      try {
        const response = await port.fetch("http://container/api/health", {
          signal: AbortSignal.timeout(1000),
        });
        await response.body?.cancel();
        if (response.ok) return;
      } catch {
        // The container HTTP server may not be ready yet.
      }
      await scheduler.wait(STARTUP_DELAY_MS);
    }
    throw new Error("Mixam API container did not become ready on port 8000.");
  }
}

export default {
  fetch(request, env) {
    return env.MIXAM_API.getByName("mixam-api").fetch(request);
  },
};
