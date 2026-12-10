# Task

A Task represents an individual item that needs to be completed.

### Attributes

- id:           unique integer identifier
- title:        non-empty text
- description:  optional text
- is_completed: boolean, false by default
- created_at:   timestamp
- updated_at:   timestamp

### Behavior

- A task can be marked as completed.
- A completed task can be marked as incomplete.
- A task's title and description can be updated.
- A task cannot exist without a title.

### Constraints

- Every task must have a unique identifier.
- The creation timestamp must not change after creation.
- The update timestamp must reflect the latest modification.