import type { Metadata } from "next";
import { GenerateForm } from "@/components/generate-form";

export const metadata: Metadata = { title: "生成 Skill" };

export default function NewPage() {
  return (
    <div className="px-5 pb-24 pt-[clamp(3rem,13svh,8rem)]">
      <h1 className="mb-10 text-center text-[clamp(2.1rem,5vw,3.5rem)] tracking-[-0.02em]">想让 AI 学会什么？</h1>
      <GenerateForm />
    </div>
  );
}
