#!/usr/bin/env node
/**
 * UserPromptSubmit hook: adds "ultrathink" prefix to user prompts.
 * Skips slash-commands and already augmented prompts.
 */

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => input += chunk);
process.stdin.on('end', () => {
  try {
    const payload = JSON.parse(input);
    const prompt = (payload.prompt || '').trimStart();

    // Skip slash-commands
    if (prompt.startsWith('/')) {
      console.log(JSON.stringify({}));
      return;
    }

    // Skip already augmented prompts (idempotency)
    if (prompt.toLowerCase().startsWith('ultrathink')) {
      console.log(JSON.stringify({}));
      return;
    }

    // Add prefix
    console.log(JSON.stringify({
      updatedPrompt: 'ultrathink\n' + payload.prompt
    }));
  } catch (e) {
    // On error - don't block, just pass through
    console.log(JSON.stringify({}));
  }
});
