import { GtmPageView } from "@/components/marketing/GtmPageView";
import { COMPARE_RESPOND_IO } from "@/lib/marketing/gtm-pages";
import { pageMetadata } from "@/lib/marketing/seo";

export const metadata = pageMetadata({ title: COMPARE_RESPOND_IO.title, description: COMPARE_RESPOND_IO.description, path: COMPARE_RESPOND_IO.path });

/** C-232: a comparison page, rendered from lib/marketing/gtm-pages.ts. Static. */
export default function Page() {
  return <GtmPageView page={COMPARE_RESPOND_IO} />;
}
