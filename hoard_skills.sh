#!/bin/bash

VAULT_DIR="$HOME/.mcp-skills-vault"
RAW_DIR="$VAULT_DIR/raw_repos"

echo "🔥 Initializing God-Mode Skill Vault..."
mkdir -p "$RAW_DIR"

# The absolute biggest skill & cursor rule repositories on GitHub right now
REPOS=(
    "https://github.com/VoltAgent/awesome-agent-skills.git"          # 700+ Official Dev Team Skills
    "https://github.com/sickn33/antigravity-awesome-skills.git"      # 1,273+ Agentic Workflows
    "https://github.com/vercel-labs/agent-skills.git"                # Vercel's Official React/Next.js rules
    "https://github.com/PatrickJS/awesome-cursorrules.git"           # The biggest Cursor community repo
    "https://github.com/JhonMA82/awesome-clinerules.git"             # Massive frontend/backend rule list
    "https://github.com/thehimel/cursor-rules-and-prompts.git"       # Strict coding standard enforcements
    "https://github.com/sparesparrow/cursor-rules.git"               # Heavy TypeScript & Agent-building rules
)

# 1. Clone them all
for repo in "${REPOS[@]}"; do
    repo_name=$(basename "$repo" .git)
    echo "⬇️  Cloning $repo_name..."
    git clone --depth 1 "$repo" "$RAW_DIR/$repo_name" 2>/dev/null || echo "Already cloned $repo_name, skipping..."
done

echo "🔄 Flattening directories and formatting for Qwen3..."

# 2. Deep-search for every relevant file type, rename, and move to the root vault
find "$RAW_DIR" -type f \( -name "*.md" -o -name "*.mdc" -o -name ".cursorrules" -o -name "*.cursorrules" \) | while read -r filepath; do
    
    # Extract repo name so we don't accidentally overwrite two files both named "SKILL.md"
    repo_name=$(echo "$filepath" | awk -F"$RAW_DIR/" '{print $2}' | cut -d'/' -f1)
    filename=$(basename "$filepath")
    
    # Clean up the name and force a .md extension
    clean_name="${repo_name}_${filename%.*}.md"
    
    # Move to the root vault
    cp "$filepath" "$VAULT_DIR/$clean_name"
done

# 3. Clean up the raw git repos to save space
rm -rf "$RAW_DIR"

# Count the loot
SKILL_COUNT=$(ls -1 "$VAULT_DIR" | grep -c "\.md$")
echo "✅ Vault fully stocked! Successfully indexed $SKILL_COUNT total skills."