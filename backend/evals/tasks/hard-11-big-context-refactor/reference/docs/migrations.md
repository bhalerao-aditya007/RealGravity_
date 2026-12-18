# Migration Notes

Legacy deployments stored tenant records under the `Account` table (`account_id`).
Run migration `002_rename_account_to_workspace.sql` before deploying 2.0.
