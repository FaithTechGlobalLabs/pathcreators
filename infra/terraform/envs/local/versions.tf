terraform {
  required_version = ">= 1.7"

  # State is a Secret in the cluster's kube-system namespace, so it lives and dies with the
  # cluster. scripts/local-staging.sh passes config_path and secret_suffix at init.
  backend "kubernetes" {
    namespace = "kube-system"
  }

  required_providers {
    helm = {
      source  = "hashicorp/helm"
      version = "~> 3.3"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.6"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.1"
    }
  }
}

provider "kubernetes" {
  config_path = var.kubeconfig_path
}

provider "helm" {
  kubernetes = {
    config_path = var.kubeconfig_path
  }
}
