# Console UI

The application provides a command-line interface for managing tasks.

### Commands

- `add <title>` creates a new task.
- `list` displays all tasks.
- `show <id>` displays a task's details.
- `complete <id>` marks a task as completed.
- `reopen <id>` marks a completed task as incomplete.
- `edit <id> <title>` updates a task's title.
- `delete <id>` deletes a task.
- `help` displays available commands.
- `exit` terminates the application.

### Output

- Each task in the list displays its ID, title and completion status.
- Completed tasks must be visually distinguishable from incomplete tasks.
- Successful operations must produce a confirmation message.
- Invalid commands must display an appropriate error message.
- Missing tasks must be reported to the user.

### Interaction

- The application accepts commands repeatedly until `exit` is entered.
- The application must not terminate after an invalid command.
- Command arguments containing spaces must be supported.