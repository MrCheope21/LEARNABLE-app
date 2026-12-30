import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { marketplace, payments } from "../../api/endpoints";
import { ErrorBanner, QueryState } from "../../components/QueryState";
import { dateTime } from "../../components/labels";
import { Icon } from "../../components/Icon";
import { Stars } from "../../components/Stars";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import { categoryIcon } from "./labels";
import { Reviews } from "./Reviews";
import { MathText } from "../../components/MathText";

/**
 * A course's marketplace page, as its author wrote it: what it covers, who it's for, what you'll
 * learn, and its size (chapters and question counts). The questions themselves show only once
 * the course is in your courses.
 */
export function ListingPage() {
  const { t } = useI18n();
  const { categoryLabel, studyLevelLabel, priceLabel, count, priorityLabel } = useLabels();
  const { listingId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const listing = useQuery({ queryKey: ["listing", listingId], queryFn: () => marketplace.get(listingId) });
  const acquire = useMutation({
    mutationFn: () => marketplace.acquire(listingId),
    onSuccess: ({ course_id }) => {
      for (const key of [["dashboard"], ["courses"], ["marketplace"], ["listing", listingId]]) {
        void queryClient.invalidateQueries({ queryKey: key });
      }
      navigate(`/courses/${course_id}`);
    },
  });
  // A paid course: the payment happens on the provider's page, then the browser comes back here
  // with ?order=…; access arrives when the provider confirms, usually within seconds.
  const [code, setCode] = useState("");
  const quote = useMutation({ mutationFn: () => payments.quote(listingId, code.trim()) });
  const applied = quote.data && quote.data.code === code.trim().toUpperCase() ? quote.data : null;
  const buy = useMutation({
    mutationFn: () => payments.checkout(listingId, applied ? applied.code : ""),
    onSuccess: ({ url }) => window.location.assign(url),
  });
  const [params, setParams] = useSearchParams();
  const orderId = params.get("order");
  const cancelled = params.get("cancelled") !== null;
  const order = useQuery({
    queryKey: ["order", orderId],
    queryFn: () => payments.order(orderId!),
    enabled: Boolean(orderId),
    refetchInterval: (query) => (query.state.data?.status === "PENDING" ? 2_000 : false),
    retry: false,
  });
  const paidCourse = order.data?.status === "PAID" ? order.data.course_id : null;
  useEffect(() => {
    if (paidCourse) {
      for (const key of [["dashboard"], ["courses"], ["marketplace"], ["listing", listingId]]) {
        void queryClient.invalidateQueries({ queryKey: key });
      }
    }
  }, [paidCourse, listingId, queryClient]);

  return (
    <div className="page listing-page">
      <p className="breadcrumbs">
        <Link to="/marketplace">← {t("nav.marketplace")}</Link>
      </p>
      {orderId && order.data?.status === "PENDING" && (
        <p className="banner info" role="status">
          {t("buy.confirming")}
        </p>
      )}
      {paidCourse && (
        <p className="banner success" role="status">
          {t("buy.done")} <Link to={`/courses/${paidCourse}`}>{t("mkt.open")}</Link>
        </p>
      )}
      {orderId && (order.isError || order.data?.status === "EXPIRED") && (
        <p className="banner warning" role="status">
          {t("buy.failed")}
        </p>
      )}
      {cancelled && (
        <p className="banner info" role="status">
          {t("buy.cancelled")}{" "}
          <button type="button" className="link" onClick={() => setParams({}, { replace: true })}>
            {t("common.dismiss")}
          </button>
        </p>
      )}
      <QueryState query={listing} label={t("mkt.loadingCourse")}>
        {(data) => (
          <>
            <header className="card listing-hero">
              <span className="listing-hero-cover" aria-hidden="true">
                <Icon name={categoryIcon[data.category]} size={40} />
              </span>
              <span className="listing-category">
                {categoryLabel[data.category]} › {studyLevelLabel[data.study_level ?? "general"]}
              </span>
              <h1>{data.title}</h1>
              {data.subtitle && <p className="listing-subtitle">{data.subtitle}</p>}
              <p className="hint">
                {t("mkt.by", { author: data.author })}
              </p>
              {data.rating_average !== null && data.rating_average !== undefined && (
                <p className="listing-rating">
                  <Stars value={data.rating_average} /> <strong>{data.rating_average.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}</strong>{" "}
                  <a href="#reviews-title" className="hint">
                    {count("review.count", data.rating_count)}
                  </a>
                </p>
              )}
              <div className="actions">
                {data.is_mine ? (
                  <span className="pill">{t("mkt.yourCourse")}{data.status !== "PUBLISHED" && ` · ${data.status === "DRAFT" ? t("mkt.draftTag") : t("mkt.notPublishedTag")}`}</span>
                ) : data.course_id ? (
                  <>
                    <span className="pill">{t("mkt.owned")}</span>
                    <Link className="button primary" to={`/courses/${data.course_id}`}>
                      {t("mkt.open")}
                    </Link>
                    <Link className="button" to={`/courses/${data.course_id}/questions`}>
                      {t("mkt.browse")}
                    </Link>
                  </>
                ) : data.has_access || data.price_cents === 0 ? (
                  <button type="button" className="primary" disabled={acquire.isPending} onClick={() => acquire.mutate()}>
                    {data.has_access ? t("mkt.addBack") : t("mkt.add", { price: priceLabel(data) })}
                  </button>
                ) : (
                  <>
                    <strong className="listing-price">{priceLabel(data)}</strong>
                    <button type="button" className="primary" disabled={!data.can_buy || buy.isPending || order.data?.status === "PENDING"} onClick={() => buy.mutate()}>
                      <Icon name="cart" size={18} /> {buy.isPending ? t("common.pleaseWait") : t("buy.button")}
                    </button>
                  </>
                )}
              </div>
              {!data.is_mine && !data.has_access && data.price_cents > 0 && <p className="hint">{data.can_buy ? t("buy.note") : t("buy.unavailable")}</p>}
              {!data.is_mine && !data.has_access && data.can_buy && (
                <form
                  className="inline-field discount-apply"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (code.trim()) quote.mutate();
                  }}
                >
                  <input value={code} maxLength={40} placeholder={t("discount.have")} aria-label={t("discount.have")} autoCapitalize="characters" onChange={(e) => setCode(e.target.value)} />
                  <button type="submit" disabled={!code.trim() || quote.isPending}>
                    {t("discount.apply")}
                  </button>
                  {applied && (
                    <span className="banner success" role="status">
                      {t("discount.applied", { n: applied.percent_off, price: priceLabel({ price_cents: applied.price_cents, currency: applied.currency }) })}
                    </span>
                  )}
                </form>
              )}
              <ErrorBanner error={acquire.error ?? buy.error ?? quote.error} />
            </header>

            <div className="listing-columns">
            <div className="listing-main">
            <section className="card">
              <h2>{t("mkt.about")}</h2>
              <p className="reading listing-description">{data.description}</p>
            </section>

            {data.author_about && (
              <section className="card" aria-labelledby="author-title">
                <h2 id="author-title">{t("mkt.aboutAuthor", { author: data.author })}</h2>
                <p className="reading">{data.author_about}</p>
              </section>
            )}

            {data.outcomes.length > 0 && (
              <section className="card">
                <h2>{t("mkt.learn")}</h2>
                <ul className="outcomes">
                  {data.outcomes.map((o, i) => (
                    <li key={i}>{o}</li>
                  ))}
                </ul>
              </section>
            )}

            {data.audience && (
              <section className="card">
                <h2>{t("mkt.audience")}</h2>
                <p className="reading">{data.audience}</p>
              </section>
            )}

            <PriorityMix priorities={data.priorities ?? []} total={data.item_count} labels={priorityLabel} />

            {data.preview.length > 0 && (
              <section className="card" aria-labelledby="preview-title">
                <h2 id="preview-title">{t("mkt.preview")}</h2>
                <p className="hint">{t("mkt.previewHint", { n: data.preview.length, chapter: data.preview_chapter ?? "" })}</p>
                <ol className="preview-list">
                  {data.preview.map((item, i) => (
                    <li key={i}>
                      <details>
                        <summary>
                          {item.question}
                          <span className={`pill priority priority-${item.priority}`}>{priorityLabel[item.priority]}</span>
                        </summary>
                        <p className="reading"><MathText text={item.answer} /></p>
                      </details>
                    </li>
                  ))}
                </ol>
              </section>
            )}

            {data.updates.length > 0 && (
              <section className="card" aria-labelledby="whats-new">
                <h2 id="whats-new">{t("updates.title")}</h2>
                <ol className="update-list">
                  {data.updates.map((update) => (
                    <li key={update.id}>
                      <p className="update-head">
                        <strong>{update.version ? t("updates.version", { n: update.version }) : t("updates.announcement")}</strong>
                        <span className="hint">{dateTime(update.created_at)}</span>
                      </p>
                      <p className="reading">{update.note}</p>
                    </li>
                  ))}
                </ol>
              </section>
            )}

            {data.published_at && <Reviews listingId={listingId} isAuthor={data.is_mine} />}
            </div>

            <aside className="listing-side">
              <CourseSheet data={data} />
              <section className="card">
                <h2>{t("course.chapters")}</h2>
                <ol className="listing-chapters">
                  {data.chapters.map((chapter, i) => (
                    <li key={i}>
                      <span>{chapter.title}</span>
                      <span className="hint">{count("unit.question", chapter.questions)}</span>
                    </li>
                  ))}
                </ol>
                <p className="hint">{t("mkt.hiddenNote")}</p>
              </section>
              {(data.related ?? []).length > 0 && (
                <section className="card" aria-labelledby="related-title">
                  <h2 id="related-title">{t("mkt.related")}</h2>
                  <ul className="related-list">
                    {(data.related ?? []).map((other) => (
                      <li key={other.id}>
                        <Link to={`/marketplace/${other.id}`}>
                          <span className="related-cover" aria-hidden="true">
                            <Icon name={categoryIcon[other.category]} size={20} />
                          </span>
                          <span>
                            <strong>{other.title}</strong>
                            <span className="hint">
                              {count("unit.question", other.item_count)} · {priceLabel(other)}
                            </span>
                          </span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </aside>
            </div>
          </>
        )}
      </QueryState>
    </div>
  );
}

/** The side card: what the course is made of and who studies it. */
function CourseSheet({ data }: { data: Schemas["ListingDetail"] }) {
  const { t } = useI18n();
  const { levelLabel, studyLevelLabel, languageName } = useLabels();
  const stats = data.stats;
  const hours = stats ? Math.floor(stats.study_minutes / 60) : 0;
  const rows: [string, string | number][] = [
    [t("concept.questions"), data.item_count],
    [t("course.chapters"), data.chapter_count],
    ...(stats
      ? ([
          [t("sheet.open"), stats.open_questions],
          [t("sheet.choice"), stats.choice_questions],
          [t("sheet.drawing"), stats.drawing_questions],
          [t("sheet.picture"), stats.picture_questions],
          [t("sheet.hint"), stats.with_hint],
        ] as [string, number][]).filter(([, n]) => n > 0)
      : []),
    ...(data.priorities?.[0]?.questions ? ([[t("sheet.essential"), data.priorities[0].questions]] as [string, number][]) : []),
    ...(stats ? ([[t("sheet.time"), hours > 0 ? t("sheet.hours", { h: hours, m: stats.study_minutes % 60 }) : t("sheet.minutes", { m: stats.study_minutes })]] as [string, string][]) : []),
    [t("mkt.statStudents"), data.acquisition_count],
    ...(stats && stats.started_percent !== null && stats.started_percent !== undefined ? ([[t("sheet.started"), `${stats.started_percent}%`]] as [string, string][]) : []),
    [t("mkt.studyLevel"), studyLevelLabel[data.study_level ?? "general"]],
    [t("mkt.level"), levelLabel[data.level]],
    [t("sheet.language"), languageName(data.language)],
    ...(data.published_at
      ? ([
          [t("sheet.published"), dateTime(data.published_at)],
          [t("sheet.updated"), dateTime(data.updated_at)],
        ] as [string, string][])
      : []),
  ];
  return (
    <section className="card" aria-labelledby="sheet-title">
      <h2 id="sheet-title">{t("sheet.title")}</h2>
      <dl className="course-sheet">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {stats && <p className="hint">{t("sheet.timeNote")}</p>}
    </section>
  );
}

/** How the course's questions split by the author's priority: what is essential, what is extra. */
function PriorityMix({ priorities, total, labels }: { priorities: Schemas["PriorityCount"][]; total: number; labels: Record<number, string> }) {
  const { t } = useI18n();
  const sum = priorities.reduce((n, p) => n + p.questions, 0);
  if (sum === 0) return null;
  return (
    <section className="card" aria-labelledby="priority-mix-title">
      <h2 id="priority-mix-title">{t("mkt.priorities")}</h2>
      <p className="hint">{t("mkt.prioritiesHint", { essential: priorities.find((p) => p.priority === 1)?.questions ?? 0, total })}</p>
      <div className="priority-bar" aria-hidden="true">
        {priorities
          .filter((p) => p.questions > 0)
          .map((p) => (
            <span key={p.priority} className={`priority-${p.priority}`} style={{ flexGrow: p.questions }} title={`${labels[p.priority]}: ${p.questions}`} />
          ))}
      </div>
      <ul className="priority-legend priority-counts">
        {priorities.map((p) => (
          <li key={p.priority}>
            <span className={`pill priority priority-${p.priority}`}>{labels[p.priority]}</span> {p.questions}
          </li>
        ))}
      </ul>
    </section>
  );
}
