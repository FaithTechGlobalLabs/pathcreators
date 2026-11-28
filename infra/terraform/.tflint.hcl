# TFLint configuration for infra/terraform. Run from this folder:
#   tflint --init --config "$(pwd)/.tflint.hcl"
#   tflint --recursive --config "$(pwd)/.tflint.hcl"
# --config with an absolute path is required: in --recursive mode TFLint otherwise
# looks for .tflint.hcl in each module folder and silently falls back to defaults.
# There is no DigitalOcean ruleset for TFLint, so only the Terraform language
# ruleset is enabled (recommended preset plus documentation rules).

config {
  # Inspect local child modules through their calls (module "x" { source = "../.." }).
  call_module_type = "local"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
  version = "0.17.0"
  source  = "github.com/terraform-linters/tflint-ruleset-terraform"
}

rule "terraform_documented_variables" {
  enabled = true
}

rule "terraform_documented_outputs" {
  enabled = true
}

rule "terraform_naming_convention" {
  enabled = true
}
