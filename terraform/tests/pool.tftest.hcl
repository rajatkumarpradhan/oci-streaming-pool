# The provider is mocked, so the tests plan the pool and streams without
# credentials or a real tenancy.
mock_provider "oci" {}

variables {
  tenancy_ocid   = "ocid1.tenancy.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  region         = "ap-mumbai-1"
  compartment_id = "ocid1.compartment.oc1..aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}

run "plans_a_private_pool_with_two_streams" {
  command = plan

  assert {
    condition     = output.stream_count == 2
    error_message = "the default plan should create two streams."
  }

  assert {
    condition     = length(output.stream_names) == 2 && contains(output.stream_names, "orders-created")
    error_message = "the planned streams should carry their names."
  }
}

run "rejects_too_many_partitions" {
  command = plan

  variables {
    streams = [{ name = "wide", partitions = 9, retention_in_hours = 48 }]
  }

  expect_failures = [var.streams]
}

run "rejects_a_short_retention" {
  command = plan

  variables {
    streams = [{ name = "short", partitions = 2, retention_in_hours = 12 }]
  }

  expect_failures = [var.streams]
}

run "rejects_duplicate_stream_names" {
  command = plan

  variables {
    streams = [
      { name = "dup", partitions = 2, retention_in_hours = 48 },
      { name = "dup", partitions = 3, retention_in_hours = 72 },
    ]
  }

  expect_failures = [var.streams]
}
