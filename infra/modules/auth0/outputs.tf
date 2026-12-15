# Only non-secret values are exported. The Mobile_App is a public client with no secret,
# and the module never outputs credentials for the Auth0 management provider.

output "api_audience" {
  description = "API identifier (audience); feeds TOKEN_AUDIENCE."
  value       = auth0_resource_server.api.identifier
}

output "mobile_client_id" {
  description = "Client ID of the Mobile_App (public identifier, not a secret)."
  value       = auth0_client.mobile.client_id
}
