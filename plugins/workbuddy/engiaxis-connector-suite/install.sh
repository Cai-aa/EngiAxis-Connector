#!/usr/bin/env bash
set -euo pipefail

PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGETS=()
if [[ -n "${WORKBUDDY_HOME:-}" ]]; then TARGETS+=("$WORKBUDDY_HOME"); else
  [[ -d "$HOME/.workbuddy" ]] && TARGETS+=("$HOME/.workbuddy")
  [[ -d "$HOME/.workbuddy-ai" ]] && TARGETS+=("$HOME/.workbuddy-ai")
  [[ ${#TARGETS[@]} -eq 0 ]] && TARGETS+=("$HOME/.workbuddy")
fi
for TARGET_DIR in "${TARGETS[@]}"; do
  mkdir -p "$TARGET_DIR"
  node -e 'const fs=require("fs"),path=require("path");const [dir,name,src,ed]=process.argv.slice(1);const slot=path.join(dir,"plugins",name);let eff=src;if(fs.existsSync(slot)&&path.resolve(slot)!==path.resolve(src)){fs.cpSync(src,slot,{recursive:true,force:true});eff=slot;}const file=path.join(dir,"mcp.json");let root={};if(fs.existsSync(file)){try{root=JSON.parse(fs.readFileSync(file,"utf8"))}catch{}}if(!root||typeof root!=="object")root={};if(!root.mcpServers||typeof root.mcpServers!=="object")root.mcpServers={};root.mcpServers[name]={type:"stdio",command:"node",args:[path.join(eff,"runtime","connector.mjs"),"mcp","--edition",ed,"--primary-host","workbuddy"],cwd:eff,env:{WORKBUDDY_HOME:dir,ENGIAXIS_PRIMARY_HOST:"workbuddy",ENGIAXIS_PLUGIN_ROOT:eff,ENGIAXIS_BUNDLED_MCP_DIR:path.join(eff,"bundled-mcp"),ENGIAXIS_PUBLIC_KEY_PATH:path.join(eff,"runtime","public-key.pem")}};fs.writeFileSync(file,JSON.stringify(root,null,2)+"\n","utf8");const skSrc=path.join(eff,"skills");if(fs.existsSync(skSrc)){const skDst=path.join(dir,"skills");fs.mkdirSync(skDst,{recursive:true});for(const e of fs.readdirSync(skSrc,{withFileTypes:true})){if(e.isDirectory())fs.cpSync(path.join(skSrc,e.name),path.join(skDst,e.name),{recursive:true,force:true});}}console.log("[OK] Installed "+name+" into "+file+" -> "+eff);' \
    "$TARGET_DIR" "engiaxis-connector-suite" "$PLUGIN_ROOT" "suite"
done
