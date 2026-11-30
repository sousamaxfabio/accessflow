# Authentication and authorization

AccessFlow uses short-lived signed JWT bearer tokens to protect approval and
audit operations.

This implementation demonstrates API keys, JWT validation, OAuth 2.0 bearer
semantics, role-based authorization, and the difference between authentication
and authorization. It is intentionally a small client-credentials-style flow,
not a complete OAuth 2.0 or OpenID Connect identity provider.

## Security problem

A single shared API key can prove that a caller knows a secret, but it does not
provide a temporary identity with explicit permissions. Sending the same
long-lived secret to every protected endpoint also increases exposure.

AccessFlow therefore uses two stages:

1. A trusted client exchanges its client secret at `/auth/token`.
2. AccessFlow returns a short-lived JWT for protected API operations.

## Clients and permissions

| Client ID | Role | Permissions |
|---|---|---|
| `accessflow-reviewer` | Reviewer | `pending:read`, `approval:write`, `audit:read` |
| `accessflow-auditor` | Auditor | `audit:read` |

A valid identity does not automatically receive every permission. For example,
an auditor receives `403 Forbidden` when attempting to approve a request.

## Obtain a reviewer token

The token endpoint accepts form-encoded client credentials:

```powershell
$tokenResponse = Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8000/auth/token" `
  -ContentType "application/x-www-form-urlencoded" `
  -Body @{
    grant_type = "client_credentials"
    client_id = "accessflow-reviewer"
    client_secret = "local-development-only"
  }

$token = $tokenResponse.access_token
```

The response contains:

```json
{
  "access_token": "<signed JWT>",
  "token_type": "bearer",
  "expires_in": 900,
  "scope": "approval:write audit:read pending:read"
}
```

Token responses include `Cache-Control: no-store` and `Pragma: no-cache`.

## Use the bearer token

```powershell
$headers = @{
  Authorization = "Bearer $token"
}

Invoke-RestMethod `
  -Method Get `
  -Uri "http://127.0.0.1:8000/access-requests/pending" `
  -Headers $headers
```

Submit an approval decision:

```powershell
$decisionBody = @{
  decision = "approve"
  comments = "Manager and security approval confirmed"
} | ConvertTo-Json

Invoke-RestMethod `
  -Method Post `
  -Uri "http://127.0.0.1:8000/access-requests/<request-id>/decision" `
  -ContentType "application/json" `
  -Headers $headers `
  -Body $decisionBody
```

The request does not contain a `reviewer` field. AccessFlow derives the reviewer
identity from the verified JWT subject.

## JWT validation

AccessFlow validates:

- the HS256 signature;
- the configured issuer;
- the configured audience;
- issued-at and expiration timestamps;
- subject, role, scope, and token ID claims;
- consistency between the role and permission scope.

The API accepts only its configured algorithm. It does not trust an algorithm
selected freely by the incoming token.

## Response meanings

- `401 Unauthorized`: the bearer token is missing, invalid, incorrectly signed,
  intended for another audience, or expired.
- `403 Forbidden`: the token is valid, but its role lacks the required
  permission.
- `200 OK`: both authentication and authorization succeeded.

## Protected endpoints

| Method | Endpoint | Required permission |
|---|---|---|
| `GET` | `/access-requests/pending` | `pending:read` |
| `POST` | `/access-requests/{id}/decision` | `approval:write` |
| `GET` | `/access-requests/{id}/audit` | `audit:read` |

## Configuration

The important environment variables are:

```text
ACCESSFLOW_APPROVAL_API_KEY
ACCESSFLOW_AUDITOR_API_KEY
ACCESSFLOW_JWT_SIGNING_KEY
ACCESSFLOW_JWT_ALGORITHM
ACCESSFLOW_JWT_ISSUER
ACCESSFLOW_JWT_AUDIENCE
ACCESSFLOW_JWT_ACCESS_TOKEN_MINUTES
```

Repository defaults are for local demonstration only. Production secrets must
be generated securely, kept outside Git, and supplied through a secrets
manager or protected deployment environment.

## Production boundary

A production deployment should normally delegate identity to an established
OAuth 2.0/OpenID Connect provider such as Microsoft Entra ID, Okta, Auth0, or
Keycloak. It should validate asymmetric signatures through published JWKS,
support key rotation and revocation, use TLS, and avoid locally managed client
secrets where workload identity is available.

The local implementation exists to demonstrate the underlying security
mechanics without pretending to replace a production identity provider.
