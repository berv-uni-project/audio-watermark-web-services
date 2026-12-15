locals {
  name_suffix = "(${var.environment})"
}

# Tenant API. The backend validates tokens against this audience (Req 3.2, 3.7).
resource "auth0_resource_server" "api" {
  name        = "${var.api_name} ${local.name_suffix}"
  identifier  = var.api_audience
  signing_alg = "RS256"

  token_lifetime                                  = var.access_token_lifetime_seconds
  allow_offline_access                            = true # permits refresh tokens for this API
  skip_consent_for_verifiable_first_party_clients = true
}

resource "auth0_resource_server_scopes" "api" {
  resource_server_identifier = auth0_resource_server.api.identifier

  dynamic "scopes" {
    for_each = var.api_scopes
    content {
      name        = scopes.key
      description = scopes.value
    }
  }
}

# Mobile_App: public native client using Authorization Code flow with PKCE.
# No client secret exists for a native app, so nothing secret is managed here (Req 3.10, 3.11).
resource "auth0_client" "mobile" {
  name        = "${var.mobile_app_name} ${local.name_suffix}"
  description = "Flutter mobile app (Authorization Code with PKCE)"
  app_type    = "native"

  is_first_party      = true
  oidc_conformant     = true
  callbacks           = var.mobile_callback_urls
  allowed_logout_urls = var.mobile_logout_urls

  grant_types = ["authorization_code", "refresh_token"]

  jwt_configuration {
    alg = "RS256"
  }

  refresh_token {
    rotation_type                = "rotating"
    expiration_type              = "expiring"
    token_lifetime               = var.refresh_token_lifetime_seconds
    idle_token_lifetime          = var.refresh_token_idle_lifetime_seconds
    infinite_token_lifetime      = false
    infinite_idle_token_lifetime = false
    leeway                       = var.refresh_token_leeway_seconds
  }
}


# Public client: no secret is sent at the token endpoint, PKCE protects the code.
resource "auth0_client_credentials" "mobile" {
  client_id             = auth0_client.mobile.id
  authentication_method = "none"
}
