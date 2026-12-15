# auth0 module

Configures the Auth0 API (resource server) and the Mobile_App native application for one
environment (Requirement 3.9).

## What it manages

- `auth0_resource_server.api`: API with RS256 tokens and offline access enabled.
- `auth0_resource_server_scopes.api`: scopes from `api_scopes`.
- `auth0_client.mobile`: native, public client. Grants are `authorization_code` and
  `refresh_token` only, so sign-in uses Authorization Code with PKCE. Refresh tokens rotate
  and expire.

## Provider configuration (done by the caller, not here)

The module declares no `provider "auth0"` block. The calling environment configures it, with
credentials from the environment so nothing is committed:

```hcl
provider "auth0" {
  domain = var.auth0_domain # not secret
  # client_id and client_secret come from AUTH0_CLIENT_ID / AUTH0_CLIENT_SECRET
  # environment variables of a machine-to-machine app with Management API access.
}
```

## Inputs

| Name | Required | Notes |
| --- | --- | --- |
| `environment` | yes | `dev`, `staging` or `prod` |
| `api_audience` | yes | Must equal the API's `TOKEN_AUDIENCE` |
| `mobile_callback_urls` | yes | No wildcards |
| `mobile_logout_urls` | no | |
| `api_scopes`, `api_name`, `mobile_app_name` | no | |
| `access_token_lifetime_seconds` | no | 300 to 86400, default 3600 |
| `refresh_token_*_seconds` | no | Absolute, idle and leeway |

## Outputs

`api_audience` and `mobile_client_id`. Both are public identifiers. The issuer and JWKS URL
are `https://<tenant domain>/` and `https://<tenant domain>/.well-known/jwks.json`.

## Secrets

The Terraform state holds the resource attributes, so use the encrypted S3 backend. Never
commit `*.tfstate` or secret tfvars.
