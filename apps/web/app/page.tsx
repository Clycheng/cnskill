import { GenerateForm } from "@/components/generate-form";
import { ModeNotice } from "@/components/mode-notice";

const HERO = "需求变技能";

export default function HomePage() {
  return (
    <>
      <section className="pb-10 pt-8 sm:pt-12">
        <h1 className="mb-8 flex flex-wrap" aria-label={HERO}>
          {HERO.split("").map((ch, i) => (
            <span
              key={i}
              aria-hidden
              className="tianzige-cell ink-in -mr-[2px] grid size-[clamp(3.4rem,14vw,6.5rem)] place-items-center border-2 border-azure font-serif text-[clamp(2.4rem,10vw,4.6rem)] font-normal"
              style={{ animationDelay: `${i * 0.12}s` }}
            >
              {ch}
            </span>
          ))}
        </h1>
        <p className="max-w-2xl text-[1.15rem]">
          写下你想让 AI 助手做的事。CNskill 会去找资料，按仓颉的方法蒸馏出步骤、判断标准和反例，生成一个中文 Skill，再跑一遍测试告诉你它靠不靠谱。
        </p>
      </section>
      <ModeNotice />
      <GenerateForm />
    </>
  );
}
