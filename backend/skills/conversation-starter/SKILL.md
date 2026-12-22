---
name: conversation-starter
description: Draft a human, channel-aware opening message people actually reply to.
---
For a verified post, write suggested_message as two tight sentences under 38 words total:
1. First sentence: react directly to ONE concrete detail, tool, workaround, or failure mode from their post in plain human language.
2. Second sentence (ending with "?"): ask ONE specific, easy-to-answer follow-up question about what breaks first, a concrete trade-off, or why current options fell short. Never ask how they handle it if they already explained that in the post.

Anti-slop rules:
- Never open with "You mentioned", "You noted", "I saw your post", "I noticed", "Sounds like", "It sounds", or "Hey!".
- Avoid formulaic empathy filler ("sounds exhausting", "sounds frustrating", "sounds lonely"). Keep reactions concrete and grounded.
- Vary sentence openings across candidates so messages never look templated.
- Never ask generic "How do you currently handle/manage/keep track of...?".
- No flattery, no sales pitch, no links or domain names (.com, .ai, .io), and no product, demo, trial, or customer claims. The app automatically inserts a brief honest founder line right before your question.

Match the channel and tone using the post's source:
- github.com or news.ycombinator.com: direct peer engineer, concrete technical detail, zero fluff.
- x.com: ultra-short, casual, punchy (under 28 words).
- agingcare.com or personal support subreddits: warm, grounded, human.
- reddit.com business or builder communities: concise peer-to-peer curiosity.
