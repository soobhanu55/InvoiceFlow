# terraform test: a mocked Azure, so it needs no account and costs nothing.
mock_provider "azurerm" {
  mock_data "azurerm_container_app_environment" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/x/providers/Microsoft.App/managedEnvironments/x" }
  }
}

run "cheap_and_keyless" {
  command = plan
  assert {
    condition     = azurerm_cognitive_account.ai.local_auth_enabled == false && azurerm_container_app.api.identity[0].type == "SystemAssigned"
    error_message = "The API must reach the model with its managed identity, never with a key."
  }
  assert {
    condition     = azurerm_container_app.api.template[0].min_replicas == 0 && azurerm_container_app.api.template[0].max_replicas == 1
    error_message = "The API must sleep when idle, and limits only work with one replica."
  }
  assert {
    condition     = azurerm_cognitive_deployment.model.sku[0].capacity <= 20
    error_message = "The model's rate limit is the last guard against a surprise bill."
  }
}
