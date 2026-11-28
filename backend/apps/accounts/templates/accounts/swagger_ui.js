const csrfHeader = "{{ csrf_header_name|escapejs }}";
const csrfCookie = "{{ csrf_cookie_name|escapejs }}=";
const csrfURL = "{{ csrf_url|escapejs }}";
let csrfBootstrap;

function currentCsrfCookie() {
  const cookie = document.cookie.split(";").map(part => part.trim())
    .find(part => part.startsWith(csrfCookie));
  return cookie ? cookie.slice(csrfCookie.length) : "";
}

async function requestInterceptor(request) {
  const method = (request.method || "GET").toUpperCase();
  const headers = request.headers ||= {};
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === csrfHeader.toLowerCase()) delete headers[key];
  }
  if (["GET", "HEAD", "OPTIONS", "TRACE"].includes(method) ||
      new URL(request.url, window.location.href).origin !== window.location.origin) {
    return request;
  }

  // The browser applies login's Set-Cookie before the next Swagger request.
  let token = currentCsrfCookie();
  if (!token) {
    // Share a bootstrap when multiple operations start after cookies were cleared.
    csrfBootstrap ??= fetch(csrfURL, {credentials: "same-origin", redirect: "error"})
      .then(response => {
        if (!response.ok) throw new Error(`CSRF bootstrap failed (${response.status}).`);
        return response.json();
      })
      .then(data => data.csrf_token)
      .finally(() => { csrfBootstrap = undefined; });
    token = await csrfBootstrap;
    token = currentCsrfCookie() || token;
  }
  if (!token) throw new Error("CSRF bootstrap returned no token. Reload Swagger and allow cookies.");
  request.credentials = "same-origin";
  // Reject redirects so this credential cannot follow a redirect to another origin.
  request.redirect = "error";
  headers[csrfHeader] = token;
  return request;
}

SwaggerUIBundle({
  ...{{ settings|safe }},
  url: "{{ schema_url|escapejs }}",
  dom_id: "#swagger-ui",
  presets: [SwaggerUIBundle.presets.apis],
  layout: "BaseLayout",
  requestInterceptor,
});
