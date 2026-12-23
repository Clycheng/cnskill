"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { RESULT, SCENES, TESTS } from "./story";

const clamp = (x: number) => Math.min(1, Math.max(0, x));

export function Film() {
  const section = useRef<HTMLElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const count = useRef<HTMLSpanElement>(null);
  const captions = useRef<(HTMLDivElement | null)[]>([]);
  const [still, setStill] = useState(false); // 减少动态效果，或显卡画不了 3D

  const travel = () => (section.current ? section.current.offsetHeight - window.innerHeight : 1);
  const top = () => (section.current ? section.current.getBoundingClientRect().top + window.scrollY : 0);

  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setStill(true);
      return;
    }
    let dead = false;
    let clean = () => {};
    (async () => {
      const { createScene } = await import("./scene");
      if (dead || !canvas.current || !stage.current) return;
      let film: ReturnType<typeof createScene>;
      try {
        film = createScene(canvas.current);
      } catch (e) {
        console.warn("影片没能启动，改用静态版", e);
        setStill(true);
        return;
      }
      const box = stage.current;
      const night = matchMedia("(prefers-color-scheme: dark)");
      const goal = { p: 0, x: 0, y: 0 };
      const now = { p: clamp((window.scrollY - top()) / travel()), x: 0, y: 0 };
      let frame = 0;
      let dirty = true;
      let seen = true;

      function draw() {
        frame = 0;
        if (!seen) return;
        goal.p = clamp((window.scrollY - top()) / travel());
        // 跟手但不生硬：每帧追上一部分
        const near = Math.abs(goal.p - now.p) < 0.0002 && Math.abs(goal.x - now.x) + Math.abs(goal.y - now.y) < 0.002;
        now.p = near ? goal.p : now.p + (goal.p - now.p) * 0.17;
        now.x += (goal.x - now.x) * 0.08;
        now.y += (goal.y - now.y) * 0.08;
        const p = now.p;
        film.render(p, now.x, now.y);

        // 明暗只在两处切换，切换本身有自己的时长，停在哪都不会卡在灰色
        const dark = night.matches || (p > 0.19 && p < 0.965);
        box.style.backgroundColor = dark ? "#000" : "#f5f5f7";
        box.style.color = dark ? "#f5f5f7" : "#1d1d1f";
        const inView = section.current!.getBoundingClientRect().bottom > 60;
        document.documentElement.dataset.film = dark && inView && !night.matches ? "dark" : "";
        SCENES.forEach((s, i) => {
          const el = captions.current[i];
          if (!el) return;
          const next = SCENES[i + 1]?.from ?? 2;
          const show = (i ? clamp((p - s.from) / 0.025) : 1) * (1 - clamp((p - (next - 0.03)) / 0.022));
          el.style.opacity = String(show);
          el.style.transform = `translateY(${(1 - show) * (p > s.from + 0.03 ? -26 : 26)}px)`;
          el.style.visibility = show > 0.01 ? "visible" : "hidden";
        });
        if (count.current) count.current.textContent = String(Math.min(TESTS, Math.round(clamp((p - 0.785) / 0.12) * TESTS)));
        dirty = !near;
        if (dirty) frame = requestAnimationFrame(draw);
      }
      const wake = () => {
        if (!frame) frame = requestAnimationFrame(draw);
      };
      const point = (e: PointerEvent) => {
        if (e.pointerType !== "mouse") return;
        goal.x = (e.clientX / window.innerWidth) * 2 - 1;
        goal.y = (e.clientY / window.innerHeight) * 2 - 1;
        wake();
      };
      const fit = () => {
        film.resize(box.clientWidth, box.clientHeight);
        wake();
      };
      const watch = new IntersectionObserver(([e]) => {
        seen = e.isIntersecting;
        if (seen) wake();
        else document.documentElement.dataset.film = "";
      });
      watch.observe(box);
      const sized = new ResizeObserver(fit);
      sized.observe(box);
      window.addEventListener("scroll", wake, { passive: true });
      window.addEventListener("pointermove", point, { passive: true });
      night.addEventListener("change", wake);
      fit();
      canvas.current.style.opacity = "1";
      clean = () => {
        cancelAnimationFrame(frame);
        watch.disconnect();
        sized.disconnect();
        window.removeEventListener("scroll", wake);
        window.removeEventListener("pointermove", point);
        night.removeEventListener("change", wake);
        document.documentElement.dataset.film = "";
        film.dispose();
      };
      if (dead) clean();
    })();
    return () => {
      dead = true;
      clean();
    };
  }, []);

  if (still) return <Storyboard />;

  return (
    <section ref={section} className="relative -mt-13 h-[820svh]" aria-label="一本书怎么变成 Skill">
      <div ref={stage} className="sticky top-0 h-svh overflow-hidden bg-bg-2 transition-colors duration-500">
        <canvas ref={canvas} aria-hidden className="absolute inset-0 size-full opacity-0 transition-opacity duration-700" />
        {SCENES.map((s, i) => (
          <div
            key={s.title}
            ref={(el) => {
              captions.current[i] = el;
            }}
            className="pointer-events-none absolute inset-x-0 top-[max(5rem,10svh)] px-6 text-center"
            style={i ? { opacity: 0, visibility: "hidden" } : undefined}
          >
            {i ? <h2 className="text-[clamp(2.1rem,5vw,4rem)] tracking-[-0.02em]">{s.title}</h2> : <h1 className="mx-auto max-w-[14em] text-[clamp(2.35rem,5.6vw,4.6rem)] tracking-[-0.025em]">{s.title}</h1>}
            <p className="mx-auto mt-3 max-w-[44em] text-[clamp(1.02rem,1.5vw,1.3rem)] text-balance [word-break:keep-all] opacity-75">
              {i === SCENES.length - 1 ? (
                <>
                  <span className="block">该不该用它，AI 判断了 {TESTS} 次，<span className="whitespace-nowrap">答对 <span ref={count} className="font-semibold tabular-nums">0</span> 次。</span></span>
                  <span className="block">{RESULT}</span>
                </>
              ) : (
                s.text
              )}
            </p>
            {i === 0 && (
              <Link href="/new" className={cn(buttonVariants({ size: "lg" }), "pointer-events-auto mt-5")}>
                开始生成
              </Link>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

/** 不播放影片时的版本：同样的内容，直接往下读。 */
function Storyboard() {
  return (
    <section className="-mt-13 bg-bg-2 px-6 py-32 text-center">
      <h1 className="mx-auto max-w-[14em] text-[clamp(2.35rem,5.6vw,4.6rem)]">{SCENES[0].title}</h1>
      <p className="mx-auto mt-4 max-w-[34em] text-balance text-label-2">{SCENES[0].text}</p>
      <Link href="/new" className={cn(buttonVariants({ size: "lg" }), "mt-6")}>
        开始生成
      </Link>
      <ol className="mx-auto mt-16 grid max-w-4xl gap-x-10 gap-y-8 text-left sm:grid-cols-2">
        {SCENES.slice(1).map((s) => (
          <li key={s.title}>
            <h2 className="text-2xl">{s.title}</h2>
            <p className="mt-2 text-label-2">{s.text || `该不该用它，AI 判断了 ${TESTS} 次，答对 ${TESTS} 次。${RESULT}`}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
