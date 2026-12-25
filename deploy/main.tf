terraform {
  required_version = ">= 1.11"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
  }
}

provider "azurerm" {
  features {}
  resource_provider_registrations = "none" # deploy.sh registers the ones this needs
}

resource "azurerm_resource_group" "this" {
  name     = "invoiceflow"
  location = var.location
}

# ---- the page: static files, so it opens at once even while the API is still asleep ----
resource "azurerm_storage_account" "web" {
  name                            = var.site_name
  resource_group_name             = azurerm_resource_group.this.name
  location                        = azurerm_resource_group.this.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
}

resource "azurerm_storage_account_static_website" "web" {
  storage_account_id = azurerm_storage_account.web.id
  index_document     = "index.html"
  error_404_document = "index.html"
}

# ---- the language model: no keys, and a rate limit that caps what a runaway loop could cost ----
resource "azurerm_cognitive_account" "ai" {
  name                  = "invoiceflow-ai"
  resource_group_name   = azurerm_resource_group.this.name
  location              = azurerm_resource_group.this.location
  kind                  = "OpenAI"
  sku_name              = "S0"
  custom_subdomain_name = "invoiceflow-ai"
  local_auth_enabled    = false
}

resource "azurerm_cognitive_deployment" "model" {
  name                 = "gpt-4.1-mini"
  cognitive_account_id = azurerm_cognitive_account.ai.id
  model {
    format  = "OpenAI"
    name    = "gpt-4.1-mini"
    version = "2025-04-14" # retired by Microsoft on 2027-04-14; the page then falls back to recorded runs
  }
  sku {
    name     = "GlobalStandard"
    capacity = 20 # thousand tokens per minute
  }
}

# ---- the API: one small container that sleeps when nobody is there ----
# A student subscription may have a single Container Apps environment, so this one is shared (created by GridArb).
data "azurerm_container_app_environment" "shared" {
  name                = var.environment_name
  resource_group_name = var.environment_resource_group
}

resource "azurerm_container_app" "api" {
  name                         = "invoiceflow"
  resource_group_name          = azurerm_resource_group.this.name
  container_app_environment_id = data.azurerm_container_app_environment.shared.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity { type = "SystemAssigned" }

  ingress {
    external_enabled           = true
    target_port                = 8000
    allow_insecure_connections = false
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0
    max_replicas = 1 # runs and limits live in memory
    container {
      name   = "api"
      image  = var.image
      cpu    = 1
      memory = "2Gi"
      env {
        name  = "AZURE_OPENAI_ENDPOINT"
        value = azurerm_cognitive_account.ai.endpoint
      }
      env {
        name  = "AZURE_OPENAI_DEPLOYMENT"
        value = azurerm_cognitive_deployment.model.name
      }
      env {
        name  = "ALLOWED_ORIGINS"
        value = trimsuffix(azurerm_storage_account.web.primary_web_endpoint, "/")
      }
      startup_probe {
        transport               = "HTTP"
        path                    = "/health"
        port                    = 8000
        interval_seconds        = 3
        failure_count_threshold = 30
      }
    }
  }
}

resource "azurerm_role_assignment" "use_model" {
  scope                = azurerm_cognitive_account.ai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_container_app.api.identity[0].principal_id
}

output "site" { value = azurerm_storage_account.web.primary_web_endpoint }
output "api" { value = "https://${azurerm_container_app.api.ingress[0].fqdn}" }
output "ai" { value = azurerm_cognitive_account.ai.endpoint }
