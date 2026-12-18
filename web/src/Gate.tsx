import { useEffect, useState, type ReactNode } from "react";

/* A decoy "kids" page in front of the app. Whatever is typed goes to POST /api/gate;
   only the server knows the code, and it answers with a silly line or unlocks the app
   (an HttpOnly cookie, which every other /api/ route checks). */

const LOCAL_SILLY = [
  "🐸 Ribbit! The frog did not understand.",
  "🎈 Whoosh, it floated away.",
  "🦄 Sparkles! Nothing happened.",
];

export function Gate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<"checking" | "locked" | "open">("checking");

  useEffect(() => {
    fetch("/api/gate/status")
      .then((r) => r.json())
      .then((d) => setState(d.unlocked ? "open" : "locked"))
      .catch(() => setState("locked"));
  }, []);

  useEffect(() => {
    document.title = state === "open" ? "MOMO · Model for Optimized Money Output" : "Wiggle Land ✨";
  }, [state]);

  if (state === "open") return <>{children}</>;
  if (state === "checking") return <div style={{ minHeight: "100vh", background: "#fff7e6" }} />;
  return <Playground onOpen={() => setState("open")} />;
}

function Playground({ onOpen }: { onOpen: () => void }) {
  const [text, setText] = useState("");
  const [answers, setAnswers] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const r = await fetch("/api/gate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const d = await r.json();
      if (d.unlocked) return onOpen();
      setAnswers((a) => [d.say ?? LOCAL_SILLY[0], ...a].slice(0, 4));
    } catch {
      setAnswers((a) => [LOCAL_SILLY[Math.floor(Math.random() * LOCAL_SILLY.length)], ...a].slice(0, 4));
    } finally {
      setText("");
      setBusy(false);
    }
  };

  return (
    <div className="wl-root">
      <style>{CSS}</style>
      <Cloud className="wl-cloud c1" />
      <Cloud className="wl-cloud c2" />
      <Sun className="wl-sun" />

      <main className="wl-main">
        <h1 className="wl-title">Wiggle Land</h1>
        <p className="wl-sub">Type a word and the friends will tell you something!</p>
        <form
          className="wl-form"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <input
            className="wl-input"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Type anything and press Enter…"
            autoComplete="off"
            spellCheck={false}
            aria-label="Type anything"
          />
        </form>
        <ul className="wl-answers">
          {answers.map((a, i) => (
            <li key={answers.length - i} className="wl-bubble" style={{ opacity: 1 - i * 0.2 }}>
              {a}
            </li>
          ))}
        </ul>
      </main>

      <div className="wl-ground">
        <Blob className="wl-char blob" />
        <Star className="wl-char star" />
        <Bunny className="wl-char bunny" />
        <Fish className="wl-char fish" />
      </div>
    </div>
  );
}

/* Original, simple characters drawn as SVG. */
const Eyes = ({ x1, x2, y }: { x1: number; x2: number; y: number }) => (
  <g className="wl-eyes">
    <circle cx={x1} cy={y} r="5" fill="#222" />
    <circle cx={x2} cy={y} r="5" fill="#222" />
    <circle cx={x1 + 1.5} cy={y - 1.5} r="1.6" fill="#fff" />
    <circle cx={x2 + 1.5} cy={y - 1.5} r="1.6" fill="#fff" />
  </g>
);

const Blob = ({ className }: { className: string }) => (
  <svg className={className} viewBox="0 0 100 90" width="110">
    <path d="M10 70 Q5 20 50 15 Q95 20 90 70 Q50 85 10 70Z" fill="#7bd389" />
    <Eyes x1={38} x2={62} y={45} />
    <path d="M40 60 Q50 68 60 60" stroke="#222" strokeWidth="3" fill="none" strokeLinecap="round" />
    <circle cx="28" cy="56" r="5" fill="#ff9fb2" opacity=".7" />
    <circle cx="72" cy="56" r="5" fill="#ff9fb2" opacity=".7" />
  </svg>
);

const Star = ({ className }: { className: string }) => (
  <svg className={className} viewBox="0 0 100 100" width="100">
    <path d="M50 5 L62 37 L96 38 L69 59 L79 92 L50 72 L21 92 L31 59 L4 38 L38 37Z" fill="#ffd34e" stroke="#f4a922" strokeWidth="3" strokeLinejoin="round" />
    <Eyes x1={41} x2={59} y={50} />
    <path d="M43 62 Q50 68 57 62" stroke="#222" strokeWidth="3" fill="none" strokeLinecap="round" />
  </svg>
);

const Bunny = ({ className }: { className: string }) => (
  <svg className={className} viewBox="0 0 100 120" width="95">
    <ellipse cx="35" cy="30" rx="10" ry="28" fill="#fff" stroke="#c9b8ff" strokeWidth="3" />
    <ellipse cx="65" cy="30" rx="10" ry="28" fill="#fff" stroke="#c9b8ff" strokeWidth="3" />
    <ellipse cx="35" cy="32" rx="4" ry="18" fill="#ffc6d6" />
    <ellipse cx="65" cy="32" rx="4" ry="18" fill="#ffc6d6" />
    <circle cx="50" cy="80" r="35" fill="#fff" stroke="#c9b8ff" strokeWidth="3" />
    <Eyes x1={38} x2={62} y={75} />
    <ellipse cx="50" cy="88" rx="5" ry="3.5" fill="#ff8fab" />
  </svg>
);

const Fish = ({ className }: { className: string }) => (
  <svg className={className} viewBox="0 0 120 70" width="110">
    <path d="M95 35 L118 15 L118 55Z" fill="#5cc8ff" />
    <ellipse cx="55" cy="35" rx="45" ry="28" fill="#8ad8ff" />
    <circle cx="35" cy="30" r="6" fill="#222" />
    <circle cx="37" cy="28" r="2" fill="#fff" />
    <path d="M20 42 Q26 47 32 42" stroke="#222" strokeWidth="3" fill="none" strokeLinecap="round" />
    <path d="M60 18 Q70 35 60 52" stroke="#5cc8ff" strokeWidth="4" fill="none" />
  </svg>
);

const Cloud = ({ className }: { className: string }) => (
  <svg className={className} viewBox="0 0 160 80" width="170">
    <path d="M30 70 Q5 70 10 50 Q12 32 35 35 Q45 10 75 15 Q100 5 112 30 Q145 25 148 50 Q152 70 125 70Z" fill="#fff" />
    <circle cx="65" cy="45" r="3.5" fill="#99a" />
    <circle cx="95" cy="45" r="3.5" fill="#99a" />
    <path d="M73 54 Q80 59 87 54" stroke="#99a" strokeWidth="2.5" fill="none" strokeLinecap="round" />
  </svg>
);

const Sun = ({ className }: { className: string }) => (
  <svg className={className} viewBox="0 0 120 120" width="120">
    <g className="wl-rays">
      {Array.from({ length: 12 }).map((_, i) => (
        <rect key={i} x="57" y="2" width="6" height="18" rx="3" fill="#ffbf3c" transform={`rotate(${i * 30} 60 60)`} />
      ))}
    </g>
    <circle cx="60" cy="60" r="32" fill="#ffd34e" />
    <Eyes x1={50} x2={70} y={56} />
    <path d="M50 68 Q60 76 70 68" stroke="#222" strokeWidth="3" fill="none" strokeLinecap="round" />
  </svg>
);

const CSS = `
.wl-root{position:relative;min-height:100vh;overflow:hidden;background:linear-gradient(#bfe9ff 0%,#fff7e6 70%);
  font-family:"Comic Sans MS","Chalkboard SE","Baloo 2",system-ui,sans-serif;color:#4a3b6b}
.wl-main{position:relative;z-index:2;max-width:560px;margin:0 auto;padding:14vh 16px 0;text-align:center}
.wl-title{font-size:clamp(40px,9vw,72px);margin:0;color:#ff7aa8;text-shadow:3px 3px 0 #fff,6px 6px 0 #ffd34e;letter-spacing:1px}
.wl-sub{font-size:18px;margin:10px 0 24px}
.wl-input{width:100%;box-sizing:border-box;font:inherit;font-size:20px;padding:16px 22px;border-radius:999px;border:4px solid #c9b8ff;
  background:#fff;color:#4a3b6b;outline:none;box-shadow:0 6px 0 #c9b8ff}
.wl-input:focus{border-color:#ff7aa8;box-shadow:0 6px 0 #ff7aa8}
.wl-answers{list-style:none;padding:0;margin:22px 0 0;display:flex;flex-direction:column;gap:10px;align-items:center}
.wl-bubble{background:#fff;border-radius:20px;padding:10px 18px;font-size:17px;box-shadow:0 4px 0 #ffd34e;animation:wl-pop .35s ease-out}
.wl-ground{position:absolute;left:0;right:0;bottom:0;height:150px;background:#a6e3a1;border-top:8px solid #7bd389;z-index:1}
.wl-char{position:absolute;bottom:60px}
.blob{left:-120px;animation:wl-walk 16s linear infinite,wl-bounce .6s ease-in-out infinite alternate}
.star{left:30%;animation:wl-jump 1.6s ease-in-out infinite,wl-spin 6s linear infinite}
.bunny{right:18%;animation:wl-hop 1.1s ease-in-out infinite}
.fish{bottom:170px;left:-130px;animation:wl-swim 11s linear infinite}
.wl-cloud{position:absolute;z-index:0;opacity:.95}
.c1{top:8%;left:-180px;animation:wl-drift 40s linear infinite}
.c2{top:22%;left:-180px;animation:wl-drift 55s linear infinite -20s}
.wl-sun{position:absolute;top:24px;right:24px;z-index:0}
.wl-rays{transform-origin:60px 60px;animation:wl-spin 14s linear infinite}
.wl-eyes{animation:wl-blink 4s infinite;transform-box:fill-box;transform-origin:center}
@keyframes wl-walk{to{transform:translateX(calc(100vw + 240px))}}
@keyframes wl-swim{0%{transform:translate(0,0)}25%{transform:translate(28vw,-30px)}50%{transform:translate(56vw,10px)}75%{transform:translate(84vw,-25px)}100%{transform:translate(calc(100vw + 260px),0)}}
@keyframes wl-drift{to{transform:translateX(calc(100vw + 360px))}}
@keyframes wl-bounce{to{margin-bottom:14px}}
@keyframes wl-jump{0%,100%{bottom:60px}50%{bottom:150px}}
@keyframes wl-hop{0%,100%{transform:translateY(0) scaleY(1)}10%{transform:translateY(0) scaleY(.85)}50%{transform:translateY(-60px) scaleY(1.05)}}
@keyframes wl-spin{to{rotate:360deg}}
@keyframes wl-blink{0%,92%,100%{transform:scaleY(1)}95%{transform:scaleY(.1)}}
@keyframes wl-pop{from{transform:scale(.6);opacity:0}to{transform:scale(1);opacity:1}}
@media (prefers-reduced-motion:reduce){.wl-root *{animation-duration:30s!important}}
`;
