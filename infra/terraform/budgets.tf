resource "google_pubsub_topic" "budget_alerts" {
  name = "${local.p}-budget-alerts"
  labels = {
    component = "budget"
  }
}

data "google_project" "this" {}

# Billing's own service account publishes budget notifications to the topic.
resource "google_pubsub_topic_iam_member" "billing_publishes" {
  topic  = google_pubsub_topic.budget_alerts.id
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:billing-budget-alert@system.gserviceaccount.com"
}

# 1) Overall credit guard: amount = credit left today; counts real cost (credits excluded).
#    Pub/Sub -> budget-guard, which stops compute when (amount - margin) is reached.
resource "google_billing_budget" "credit_guard" {
  billing_account = var.billing_account_id
  display_name    = "${local.p}-budget-credit-guard"

  budget_filter {
    projects               = ["projects/${data.google_project.this.number}"]
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
    custom_period {
      start_date {
        year  = var.budget_start_date.year
        month = var.budget_start_date.month
        day   = var.budget_start_date.day
      }
      end_date {
        year  = var.budget_end_date.year
        month = var.budget_end_date.month
        day   = var.budget_end_date.day
      }
    }
  }

  amount {
    specified_amount {
      currency_code = var.billing_currency
      units         = tostring(floor(var.credit_remaining_billing))
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    # the shutdown point, also as an e-mail
    threshold_percent = (var.credit_remaining_billing - var.guard_margin_usd * local.usd) / var.credit_remaining_billing
  }

  all_updates_rule {
    pubsub_topic                   = google_pubsub_topic.budget_alerts.id
    schema_version                 = "1.0"
    disable_default_iam_recipients = false # billing admins still get e-mails
  }
}

# 2) Monthly e-mail alerts at $30 / $60 / $80. No shutdown.
resource "google_billing_budget" "monthly" {
  billing_account = var.billing_account_id
  display_name    = "${local.p}-budget-monthly"

  budget_filter {
    projects               = ["projects/${data.google_project.this.number}"]
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
    calendar_period        = "MONTH"
  }

  amount {
    specified_amount {
      currency_code = var.billing_currency
      units         = tostring(floor(var.monthly_budget_usd * local.usd))
    }
  }

  dynamic "threshold_rules" {
    for_each = var.monthly_alert_usd
    content {
      threshold_percent = threshold_rules.value / var.monthly_budget_usd
    }
  }
}
