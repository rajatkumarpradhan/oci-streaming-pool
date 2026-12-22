terraform {
  required_version = ">= 1.9.0"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 6.0.0"
    }
  }
}

provider "oci" {
  tenancy_ocid = var.tenancy_ocid
  region       = var.region
}

variable "tenancy_ocid" {
  description = "Tenancy OCID. Only needed for a real plan or apply."
  type        = string
}

variable "region" {
  description = "Region identifier, for example ap-mumbai-1."
  type        = string
}

variable "compartment_id" {
  description = "Compartment for the pool and its streams."
  type        = string
}

variable "pool_name" {
  description = "Stream pool display name."
  type        = string
  default     = "orders-events-pool"
}

variable "streams" {
  description = "Streams to create. Partitions must be 1..5 and retention 24..168 hours."
  type = list(object({
    name               = string
    partitions         = number
    retention_in_hours = number
  }))
  default = [
    { name = "orders-created", partitions = 3, retention_in_hours = 48 },
    { name = "orders-shipped", partitions = 2, retention_in_hours = 72 },
  ]

  validation {
    condition     = length(var.streams) > 0
    error_message = "at least one stream is required."
  }

  validation {
    condition     = alltrue([for s in var.streams : s.partitions >= 1 && s.partitions <= 5])
    error_message = "partitions must be between 1 and 5, the range the service accepts."
  }

  validation {
    condition     = alltrue([for s in var.streams : s.retention_in_hours >= 24 && s.retention_in_hours <= 168])
    error_message = "retention_in_hours must be between 24 and 168."
  }

  validation {
    condition     = length(distinct([for s in var.streams : s.name])) == length(var.streams)
    error_message = "stream names must be unique."
  }
}

resource "oci_streaming_stream_pool" "this" {
  compartment_id = var.compartment_id
  name           = var.pool_name

  freeform_tags = {
    managed_by = "streamaudit"
  }
}

# One stream per entry. The pool id comes from the resource above, so a stream
# can never land in another pool by accident.
resource "oci_streaming_stream" "this" {
  for_each = { for stream in var.streams : stream.name => stream }

  name               = each.value.name
  partitions         = each.value.partitions
  retention_in_hours = each.value.retention_in_hours
  stream_pool_id     = oci_streaming_stream_pool.this.id
  compartment_id     = var.compartment_id
}

output "pool_id" {
  description = "OCID of the stream pool."
  value       = oci_streaming_stream_pool.this.id
}

output "stream_names" {
  description = "Names of the streams this plan creates."
  value       = [for stream in oci_streaming_stream.this : stream.name]
}

output "stream_count" {
  description = "How many streams the plan creates."
  value       = length(var.streams)
}
