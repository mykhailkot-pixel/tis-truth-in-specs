---
import domain/task.soti.md
inport storage/task_storage.soti.md
---

# Task Service

Task Service provides application-level operations for managing Task entities.

## Operations

- create_task(title, description): creates and stores a new task.
- get_task(id): retrieves a task by its identifier.
- get_all_tasks(): retrieves all stored tasks.
- update_task(id, title, description): updates an existing task.
- complete_task(id): marks a task as completed.
- reopen_task(id): marks a completed task as incomplete.
- delete_task(id): deletes an existing task.

## Behavior

- New tasks must be created as incomplete.
- Task titles must not be empty or contain only whitespace.
- Updating a task must preserve its identifier and creation timestamp.
- Every successful modification must update the task's updated_at timestamp.
- Completing an already completed task must not produce an error.
- Reopening an incomplete task must not produce an error.
- Operations targeting nonexistent tasks must produce an appropriate error.

## Constraints

- Task Service must use Task Storage for persistence.
- Task Service must not access the database directly.
- Task Service must enforce Task-related business rules.
- Task Service must not depend on the Console UI.