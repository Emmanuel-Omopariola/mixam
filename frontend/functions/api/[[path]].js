export async function onRequest({ request, env }) {
  const configuredOrigin = env.MIXAM_API_ORIGIN;
  if (!configuredOrigin) {
    return new Response("MIXAM_API_ORIGIN is not configured.", { status: 503 });
  }

  let backendOrigin;
  try {
    backendOrigin = new URL(configuredOrigin);
  } catch {
    return new Response("MIXAM_API_ORIGIN must be a valid HTTPS origin.", {
      status: 500,
    });
  }
  if (backendOrigin.protocol !== "https:" || backendOrigin.pathname !== "/") {
    return new Response("MIXAM_API_ORIGIN must be a valid HTTPS origin.", {
      status: 500,
    });
  }

  const upstream = new URL(request.url);
  upstream.protocol = backendOrigin.protocol;
  upstream.host = backendOrigin.host;
  return fetch(new Request(upstream, request));
}
