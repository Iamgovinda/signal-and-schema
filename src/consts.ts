export const SITE = {
  title: 'Gobinda Jamakatel',
  tagline: 'Data engineering, software, and the systems around them.',
  description:
    'Portfolio and engineering notes by Gobinda Prasad Jamakatel, a data and software engineer in Nepal.',
  author: {
    name: 'Gobinda Prasad Jamakatel',
    role: 'Software & Data Engineer',
    location: 'Nepal',
    email: 'jamkatelgovinda1@gmail.com',
    bio: 'I build data platforms and the software around them. I write about pipelines, databases, cloud architecture, and the small decisions that make systems reliable.',
    links: {
      github: 'https://github.com/iamgovinda',
      linkedin: 'https://www.linkedin.com/in/gobindajamkatel/',
    },
  },
  locale: 'en',
  themeColor: '#e2571e',
} as const;

export const NAV_LINKS = [
  { href: '/', label: 'Home' },
  { href: '/#experience', label: 'Experience' },
  { href: '/#projects', label: 'Projects' },
  { href: '/blog/', label: 'Writing' },
  { href: 'https://iamgovinda.github.io/AlgoViz/', label: 'AlgoViz' },
  { href: '/about/', label: 'About' },
] as const;

export type Category = {
  slug: string;
  name: string;
  shortName: string;
  description: string;
  /** Accent hue used for category chips and OG cards. */
  accent: string;
};

/**
 * The canonical category list. The Python content pipeline reads the same
 * list from config/blog.config.json — keep the two in sync.
 */
export const CATEGORIES: Category[] = [
  {
    slug: 'data-engineering',
    name: 'Data Engineering',
    shortName: 'Data Engineering',
    description:
      'Pipelines, ingestion patterns, orchestration, data quality, and the operational realities of moving data at scale.',
    accent: '#e2571e',
  },
  {
    slug: 'python',
    name: 'Python Programming',
    shortName: 'Python',
    description:
      'Idiomatic Python, typing, packaging, async patterns, and the standard library details that make code easier to own.',
    accent: '#2b6cb0',
  },
  {
    slug: 'sql-databases',
    name: 'SQL & Database Engineering',
    shortName: 'SQL & Databases',
    description:
      'Query design, indexing, transactions, execution plans, and database internals explained with working examples.',
    accent: '#0f766e',
  },
  {
    slug: 'spark-pyspark',
    name: 'Apache Spark & PySpark',
    shortName: 'Spark & PySpark',
    description:
      'Distributed data processing with Spark: joins, shuffles, partitioning, tuning, and production patterns in PySpark.',
    accent: '#c2410c',
  },
  {
    slug: 'azure-data-engineering',
    name: 'Azure Data Engineering',
    shortName: 'Azure Data',
    description:
      'Azure Data Factory, Synapse, Storage, and the integration patterns that hold a cloud data platform together.',
    accent: '#0078d4',
  },
  {
    slug: 'databricks',
    name: 'Azure Databricks',
    shortName: 'Databricks',
    description:
      'Delta Lake, Unity Catalog, notebooks in production, cluster strategy, and the operational side of Databricks.',
    accent: '#b91c1c',
  },
  {
    slug: 'snowflake',
    name: 'Snowflake',
    shortName: 'Snowflake',
    description:
      'Warehouse design, clustering, streams and tasks, cost control, and performance work in Snowflake.',
    accent: '#0284c7',
  },
  {
    slug: 'data-warehousing',
    name: 'Data Warehousing & Modeling',
    shortName: 'Warehousing',
    description:
      'Dimensional modeling, slowly changing dimensions, normalization trade-offs, and designing schemas that age well.',
    accent: '#7c3aed',
  },
  {
    slug: 'airflow',
    name: 'Apache Airflow',
    shortName: 'Airflow',
    description:
      'DAG design, idempotent tasks, scheduling, backfills, and running Airflow without waking up at night.',
    accent: '#0e7490',
  },
  {
    slug: 'dbt',
    name: 'dbt',
    shortName: 'dbt',
    description:
      'Analytics engineering with dbt: model contracts, testing, incremental strategies, and project structure.',
    accent: '#ea580c',
  },
  {
    slug: 'ai-llms',
    name: 'AI & LLMs',
    shortName: 'AI & LLMs',
    description:
      'Applied large language models, prompt and context engineering, evaluation, and building AI features that behave.',
    accent: '#6d28d9',
  },
  {
    slug: 'rag-vector-databases',
    name: 'RAG & Vector Databases',
    shortName: 'RAG & Vectors',
    description:
      'Retrieval-augmented generation, embeddings, chunking, hybrid search, and vector store selection.',
    accent: '#be185d',
  },
  {
    slug: 'software-engineering',
    name: 'Software Engineering',
    shortName: 'Software Engineering',
    description:
      'Testing, refactoring, code review, API design, and the practices that keep a codebase pleasant to change.',
    accent: '#1d4ed8',
  },
  {
    slug: 'system-design',
    name: 'System Design',
    shortName: 'System Design',
    description:
      'Architecture trade-offs, consistency, queues, caching, and back-of-the-envelope reasoning for real systems.',
    accent: '#334155',
  },
  {
    slug: 'cloud-computing',
    name: 'Cloud Computing',
    shortName: 'Cloud',
    description:
      'Cloud architecture, identity, networking, storage economics, and portability between providers.',
    accent: '#0369a1',
  },
  {
    slug: 'devops-cicd',
    name: 'DevOps & CI/CD',
    shortName: 'DevOps & CI/CD',
    description:
      'Pipelines, containers, infrastructure as code, observability, and shipping software without ceremony.',
    accent: '#15803d',
  },
  {
    slug: 'learning-journey',
    name: 'Learning Journey',
    shortName: 'Learning',
    description:
      'Field notes from studying, building, and occasionally breaking things — what worked, what did not, and why.',
    accent: '#a16207',
  },
];

export const CATEGORY_MAP = new Map(CATEGORIES.map((c) => [c.slug, c]));

export function categoryBySlug(slug: string): Category | undefined {
  return CATEGORY_MAP.get(slug);
}

export function categoryByName(name: string): Category | undefined {
  const normalized = name.trim().toLowerCase();
  return CATEGORIES.find(
    (c) => c.name.toLowerCase() === normalized || c.slug === normalized || c.shortName.toLowerCase() === normalized,
  );
}
