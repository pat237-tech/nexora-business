import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, firstError, setAccessToken } from "./api";

function reply(status: number, body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

describe("client API", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    setAccessToken(null);
  });

  it("envoie le jeton d'accès et jamais de cookie vers un autre domaine", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() => reply(200, { ok: true }));
    setAccessToken("abc");
    await api("GET", "/tenant/");
    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("/api/tenant/");
    expect((init as RequestInit).credentials).toBe("same-origin");
    expect((init as RequestInit).headers).toMatchObject({ Authorization: "Bearer abc" });
  });

  it("renouvelle la session une fois sur un 401 puis rejoue la requête", async () => {
    const spy = vi.spyOn(globalThis, "fetch")
      .mockImplementationOnce(() => reply(401, { error: "token_not_valid" }))
      .mockImplementationOnce(() => reply(200, { access: "nouveau" }))
      .mockImplementationOnce(() => reply(200, { name: "Boutique" }));
    setAccessToken("expire");
    const data = await api<{ name: string }>("GET", "/tenant/");
    expect(data.name).toBe("Boutique");
    expect(spy).toHaveBeenCalledTimes(3);
  });

  it("remonte les messages d'erreur de mot de passe", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() => reply(400, { error: "invalid", password: ["Trop court."] }));
    const err = await api("POST", "/auth/register", {}).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(firstError(err, "x")).toBe("Trop court.");
  });
});
