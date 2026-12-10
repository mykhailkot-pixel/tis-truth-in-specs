# Task Storage

Task Storage provides persistent storage for Task entities using SQLite.

### Operations

- create_task(task): stores a new task.
- get_task(id): retrieves a task by its identifier.
- get_all_tasks(): retrieves all stored tasks.
- update_task(task): updates an existing task.
- delete_task(id): removes a task from storage.

### Behavior

- All task data must persist between application restarts.
- Tasks must be retrieved in descending creation date order.
- Updating a nonexistent task must produce an error.
- Deleting a nonexistent task must produce an error.
- Creating a task must assign a unique identifier.

### Constraints

- Storage must preserve all Task attributes.
- Database operations must not leave partially applied changes.
- The SQLite database must be created automatically if it does not exist.