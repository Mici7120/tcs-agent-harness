---
name: iac-devops-audit
description: Validate, lint, and audit Terraform (HCL) and Ansible (YAML/Jinja2) infrastructure-as-code changes safely without destructive side effects.
---
# IaC & DevOps Validation Skill (Terraform & Ansible)

Follow these non-destructive verification rules whenever working on Terraform or Ansible repositories:

## 1. Terraform / OpenTofu Guardrails
1. **Never** run `terraform apply -auto-approve` or `terraform destroy`.
2. Format and validate statically first:
   - `terraform fmt -check -recursive`
   - `terraform init -backend=false` (when checking syntax without remote state locks)
   - `terraform validate`
3. Security & State Review:
   - Flag wildcard IAM permissions (`Action = "*"` or `Resource = "*"`), public S3/GCS buckets, and `0.0.0.0/0` ingress on SSH/RDP/DB ports.
   - Ensure variables containing secrets specify `sensitive = true` and are never hardcoded in `.tf` or `.tfvars` committed to git.

## 2. Ansible Playbook & Role Guardrails
1. Verify syntax and dry-run idempotency before live execution:
   - `ansible-playbook playbook.yml --syntax-check`
   - `ansible-playbook playbook.yml --check --diff`
2. Ensure tasks use fully-qualified collection names (`ansible.builtin.*`), explicit `changed_when` / `failed_when` on `command`/`shell` modules, and `no_log: true` whenever handling credentials or tokens.
