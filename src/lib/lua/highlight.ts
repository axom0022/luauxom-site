const KEYWORDS = new Set([
  "and","break","do","else","elseif","end","false","for","function","goto","if","in",
  "local","nil","not","or","repeat","return","then","true","until","while","continue"
]);
const GLOBALS = new Set([
  "print","warn","error","type","typeof","tostring","tonumber","pcall","xpcall","pairs","ipairs","next",
  "select","unpack","table","string","math","bit32","buffer","coroutine","task","game","workspace","script",
  "Instance","Vector3","Vector2","CFrame","Color3","UDim2","Enum","require","loadstring","getfenv","setfenv",
  "rawget","rawset","rawequal","setmetatable","getmetatable","newproxy","assert","collectgarbage"
]);

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function highlightLua(code: string): string {
  let out = "";
  let i = 0;
  const n = code.length;
  while (i < n) {
    const ch = code[i];
    if (ch === "-" && code[i+1] === "-") {
      if (code[i+2] === "[") {
        let eq = 0; let j = i + 3;
        while (j < n && code[j] === "=") { eq++; j++; }
        if (code[j] === "[") {
          const close = "]" + "=".repeat(eq) + "]";
          const end = code.indexOf(close, j + 1);
          const stop = end === -1 ? n : end + close.length;
          out += `<span class="tok-com">${esc(code.slice(i, stop))}</span>`;
          i = stop; continue;
        }
      }
      let j = i + 2;
      while (j < n && code[j] !== "\n") j++;
      out += `<span class="tok-com">${esc(code.slice(i, j))}</span>`;
      i = j; continue;
    }
    if (ch === "[") {
      let eq = 0; let j = i + 1;
      while (j < n && code[j] === "=") { eq++; j++; }
      if (code[j] === "[") {
        const close = "]" + "=".repeat(eq) + "]";
        const end = code.indexOf(close, j + 1);
        const stop = end === -1 ? n : end + close.length;
        out += `<span class="tok-str">${esc(code.slice(i, stop))}</span>`;
        i = stop; continue;
      }
    }
    if (ch === '"' || ch === "'") {
      const q = ch; let j = i + 1;
      while (j < n) {
        if (code[j] === "\\") { j += 2; continue; }
        if (code[j] === q) { j++; break; }
        if (code[j] === "\n") break;
        j++;
      }
      out += `<span class="tok-str">${esc(code.slice(i, j))}</span>`;
      i = j; continue;
    }
    if (/[0-9]/.test(ch) || (ch === "." && /[0-9]/.test(code[i+1] || ""))) {
      let j = i;
      if (ch === "0" && (code[i+1] === "x" || code[i+1] === "X")) {
        j += 2;
        while (j < n && /[0-9a-fA-F_]/.test(code[j])) j++;
        if (code[j] === ".") { j++; while (j < n && /[0-9a-fA-F_]/.test(code[j])) j++; }
        if (code[j] === "p" || code[j] === "P") { j++; if (code[j]==="+"||code[j]==="-") j++; while (j < n && /[0-9]/.test(code[j])) j++; }
      } else {
        while (j < n && /[0-9_]/.test(code[j])) j++;
        if (code[j] === ".") { j++; while (j < n && /[0-9_]/.test(code[j])) j++; }
        if (code[j] === "e" || code[j] === "E") { j++; if (code[j]==="+"||code[j]==="-") j++; while (j < n && /[0-9]/.test(code[j])) j++; }
      }
      out += `<span class="tok-num">${esc(code.slice(i, j))}</span>`;
      i = j; continue;
    }
    if (/[A-Za-z_]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_]/.test(code[j])) j++;
      const word = code.slice(i, j);
      if (KEYWORDS.has(word)) out += `<span class="tok-kw">${word}</span>`;
      else if (GLOBALS.has(word)) out += `<span class="tok-fn">${word}</span>`;
      else out += `<span class="tok-name">${esc(word)}</span>`;
      i = j; continue;
    }
    if ("+-*/%^#=<>~;:,.{}[]()".includes(ch)) {
      let op = ch;
      const two = code.slice(i, i+2);
      const three = code.slice(i, i+3);
      if (["==","~=","<=",">=","..","::","//"].includes(two)) op = two;
      if (three === "...") op = three;
      out += `<span class="tok-op">${esc(op)}</span>`;
      i += op.length; continue;
    }
    out += esc(ch);
    i++;
  }
  return out;
}
