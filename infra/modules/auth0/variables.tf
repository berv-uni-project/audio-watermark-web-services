variable "environment" {
  description = "Environment name, used in resource names."
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "api_name" {
  description = "Display name of the Auth0 API (resource server)."
  type        = string
  default     = "Audio Watermark API"
}

variable "api_audience" {
  description = "API identifier (audience). Must match the API's TOKEN_AUDIENCE setting."
  type        = string

  validation {
    condition     = can(regex("^https?://", var.api_audience))
    error_message = "api_audience must be a URL-style identifier, for example https://api.example.com."
  }
}

variable "api_scopes" {
  description = "Scopes defined on the API, as a map of scope name to description."
  type        = map(string)
  default = {
    "jobs:read"  = "Read own watermarking jobs"
    "jobs:write" = "Create watermarking jobs and request uploads"
  }
}

variable "access_token_lifetime_seconds" {
  description = "Access token lifetime for the API, in seconds."
  type        = number
  default     = 3600

  validation {
    condition     = var.access_token_lifetime_seconds >= 300 && var.access_token_lifetime_seconds <= 86400
    error_message = "access_token_lifetime_seconds must be between 300 and 86400."
  }
}

variable "mobile_app_name" {
  description = "Display name of the Mobile_App application."
  type        = string
  default     = "Audio Watermark Mobile"
}

variable "mobile_callback_urls" {
  description = "Allowed callback URLs for the Mobile_App (custom scheme or HTTPS app links)."
  type        = list(string)

  validation {
    condition     = length(var.mobile_callback_urls) > 0 && !contains(var.mobile_callback_urls, "*")
    error_message = "mobile_callback_urls must be non-empty and must not contain a wildcard."
  }
}

variable "mobile_logout_urls" {
  description = "Allowed logout URLs for the Mobile_App."
  type        = list(string)
  default     = []
}

variable "refresh_token_idle_lifetime_seconds" {
  description = "Idle lifetime of a rotating refresh token, in seconds."
  type        = number
  default     = 1209600 # 14 days
}

variable "refresh_token_lifetime_seconds" {
  description = "Absolute lifetime of a refresh token, in seconds."
  type        = number
  default     = 2592000 # 30 days
}

variable "refresh_token_leeway_seconds" {
  description = "Leeway that tolerates a retried refresh request after rotation, in seconds."
  type        = number
  default     = 10
}
