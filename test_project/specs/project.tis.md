---
import domain/domain.tis.md
import interface/interface.tis.md
import services/services.tis.md
import storage/storage.tis.md
---

# Todoer

Todoer is a personal ToDo app.

### Tech Stack

- Django
- Tailwind CSS

### Data

- Todo list item
  - content: plain text
  - created_at
  - marked_as_done_at

### Users and permissions

- users can sign in with Google (no email/password sign in)
- every user sees only their own todo items

### User stories

- add a new entry
- mark entry as Done (checkbox)
- remove an entry