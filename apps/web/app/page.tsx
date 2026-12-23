import Link from "next/link";
import { Film } from "@/components/film/film";
import { GenerateForm } from "@/components/generate-form";
import { SkillIcon } from "@/components/skill-icon";
import { buttonVariants } from "@/components/ui/button";
import { api, type SkillSummary } from "@/lib/api";

export const dynamic = "force-dynamic";

const SAMPLE = "obviously-awesome";

export default async function HomePage() {
  const sample = await api<SkillSummary>(`/api/skills/${SAMPLE}`).catch(() => null);
  return (
    <>
      <Film />
      {sample && (
        <section className="bg-bg-2 px-5 pb-24 sm:pb-32">
          <div className="mx-auto flex max-w-3xl flex-col items-center gap-5 rounded-[28px] bg-card p-6 text-center shadow-pop sm:flex-row sm:p-7 sm:text-left">
            <SkillIcon slug={sample.slug} name={sample.name_zh} className="size-20 text-[2.3rem]" />
            <div className="min-w-0 flex-1">
              <h2 className="text-[1.45rem]">例子里的 Skill，可以打开看。</h2>
              <p className="mt-1.5 text-label-2">{sample.name_zh}。里面的文件和来源说明都能看，也可以下载使用。</p>
            </div>
            <Link href={`/skills/${sample.slug}`} className={buttonVariants()}>查看 Skill</Link>
          </div>
        </section>
      )}
      <section className="px-5 py-24 sm:py-32" aria-labelledby="make">
        <h2 id="make" className="mb-10 text-center text-[clamp(2.1rem,5vw,3.5rem)] tracking-[-0.02em]">想让 AI 学会什么？</h2>
        <GenerateForm />
      </section>
    </>
  );
}
