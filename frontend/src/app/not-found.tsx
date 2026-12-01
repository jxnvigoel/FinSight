import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-[700px] px-6 py-16">
      <h1 className="text-[22px] font-bold">That page does not exist</h1>
      <Link href="/" className="mt-3 inline-block text-link underline">Back to companies</Link>
    </main>
  );
}
