---
name: gws-gmail
description: Gmail operations using gws CLI
---

## Search messages

Search for emails using Gmail query syntax.

```bash
gws gmail search --query "from:sarah subject:contract" --max-results 10
```

## Send and reply

Compose new messages or reply to existing threads.

```bash
gws gmail send --to "user@example.com" --subject "Update" --body "Hello"
gws gmail reply --message-id MSG_ID --body "Thanks"
```

## Attachments

Download or upload file attachments from Gmail messages.

```bash
gws gmail attachment download --message-id MSG_ID --attachment-id ATT_ID --output ./downloads/
gws gmail attachment list --message-id MSG_ID
```

## Labels and filters

Organize messages with labels and create filters.

```bash
gws gmail labels list
gws gmail labels apply --message-id MSG_ID --label "Important"
gws gmail filter create --from "boss@company.com" --label "Priority"
```
