import { questionImageKey } from "../../api/queryKeys";
import { learningItems } from "../../api/endpoints";
import { AuthImage } from "../../components/AuthImage";
import { SourceLink, type SourceRef } from "../source/SourcePanel";
import { useI18n } from "../../i18n";

export function Points({ title, points }: { title: string; points: string[] }) {
  return (
    <section className="points">
      <h3>{title}</h3>
      <ul>
        {points.map((point, index) => (
          <li key={index}>{point}</li>
        ))}
      </ul>
    </section>
  );
}

export function Sources({ sources, openSource }: { sources: SourceRef[]; openSource: (source: SourceRef) => void }) {
  const { t } = useI18n();
  if (sources.length === 0) return null;
  return (
    <section className="sources">
      <h3>{t("study.sources")}</h3>
      <ul>
        {sources.map((source) => (
          <li key={source.chunk_id}>
            <SourceLink source={source} onOpen={openSource} />
          </li>
        ))}
      </ul>
    </section>
  );
}

export function QuestionImage({ itemId }: { itemId: string }) {
  const { t } = useI18n();
  return <AuthImage queryKey={questionImageKey(itemId)} load={() => learningItems.questionImage(itemId)} alt={t("qimage.alt")} className="question-image" />;
}

export function ReferenceDrawing({ itemId }: { itemId: string }) {
  const { t } = useI18n();
  return (
    <AuthImage
      queryKey={["reference-drawing", itemId]}
      load={() => learningItems.referenceDrawing(itemId)}
      alt={t("study.refDrawing")}
      className="drawing-image"
    />
  );
}
