import { AutomationPageView, automationMetadata } from "@/components/marketing/automations/AutomationPageView";
import { automationPage } from "@/lib/marketing/automation-pages";

/** /whatsapp (C-232): what can be automated on WhatsApp, one of the pages in lib/marketing/automation-pages. Static. */
const PAGE = automationPage("/whatsapp");

export const metadata = automationMetadata(PAGE);

export default function Page() {
  return <AutomationPageView page={PAGE} />;
}
