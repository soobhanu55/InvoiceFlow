variable "location" {
  type    = string
  default = "germanywestcentral"
}

variable "site_name" {
  description = "Globally unique. It becomes the first part of the website address."
  type        = string
  default     = "invoiceflowlive"
  validation {
    condition     = can(regex("^[a-z0-9]{3,24}$", var.site_name))
    error_message = "3 to 24 lowercase letters and digits."
  }
}

variable "environment_name" {
  type    = string
  default = "arena"
}

variable "environment_resource_group" {
  type    = string
  default = "gridarb-arena"
}

variable "image" {
  type    = string
  default = "ghcr.io/soobhanu55/invoiceflow-live:latest"
}
