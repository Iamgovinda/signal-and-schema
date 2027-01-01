export const SITE = {
  title: 'Gobinda Jamakatel',
  tagline: 'I work on data platforms, backend systems, and the problems around them.',
  description:
    'I’m Gobinda Jamakatel, a software and data engineer in Nepal. This is where I share the projects I work on and what I learn along the way.',
  author: {
    name: 'Gobinda Prasad Jamakatel',
    role: 'Software & Data Engineer',
    location: 'Nepal',
    email: 'jamkatelgovinda1@gmail.com',
    bio: 'I work with data platforms and backend software. Here I share what I’m building, what I’m learning, and the things I’ve figured out while working with pipelines, databases, and cloud services.',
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
      'Moving data from one system to another, keeping it accurate, and making sure the pipelines keep running.',
    accent: '#e2571e',
  },
  {
    slug: 'python',
    name: 'Python Programming',
    shortName: 'Python',
    description:
      'Python patterns, useful libraries, async code, and ways to keep projects easy to test and maintain.',
    accent: '#2b6cb0',
  },
  {
    slug: 'sql-databases',
    name: 'SQL & Database Engineering',
    shortName: 'SQL & Databases',
    description:
      'SQL queries, indexes, transactions, and execution plans, with examples of what happens inside the database.',
    accent: '#0f766e',
  },
  {
    slug: 'spark-pyspark',
    name: 'Apache Spark & PySpark',
    shortName: 'Spark & PySpark',
    description:
      'Working with Spark and PySpark, from joins and shuffles to partitioning and tuning jobs that run in production.',
    accent: '#c2410c',
  },
  {
    slug: 'azure-data-engineering',
    name: 'Azure Data Engineering',
    shortName: 'Azure Data',
    description:
      'Using Azure Data Factory, Synapse, and Storage to move and manage data in the cloud.',
    accent: '#0078d4',
  },
  {
    slug: 'databricks',
    name: 'Azure Databricks',
    shortName: 'Databricks',
    description:
      'Databricks in practice: Delta Lake, Unity Catalog, job setup, and keeping workloads reliable and affordable.',
    accent: '#b91c1c',
  },
  {
    slug: 'snowflake',
    name: 'Snowflake',
    shortName: 'Snowflake',
    description:
      'Building and maintaining Snowflake warehouses, including data loading, query performance, and cost control.',
    accent: '#0284c7',
  },
  {
    slug: 'data-warehousing',
    name: 'Data Warehousing & Modeling',
    shortName: 'Warehousing',
    description:
      'Designing fact and dimension tables, handling changing records, and choosing a model that works for reporting.',
    accent: '#7c3aed',
  },
  {
    slug: 'airflow',
    name: 'Apache Airflow',
    shortName: 'Airflow',
    description:
      'Building Airflow workflows that are safe to rerun, easy to monitor, and less likely to break overnight.',
    accent: '#0e7490',
  },
  {
    slug: 'dbt',
    name: 'dbt',
    shortName: 'dbt',
    description:
      'Organising dbt projects, testing models, and deciding when incremental models make sense.',
    accent: '#ea580c',
  },
  {
    slug: 'ai-llms',
    name: 'AI & LLMs',
    shortName: 'AI & LLMs',
    description:
      'Using language models in real applications, testing their responses, and handling the cases where they get things wrong.',
    accent: '#6d28d9',
  },
  {
    slug: 'rag-vector-databases',
    name: 'RAG & Vector Databases',
    shortName: 'RAG & Vectors',
    description:
      'How RAG works, how to split and retrieve documents, and how to choose a vector database.',
    accent: '#be185d',
  },
  {
    slug: 'software-engineering',
    name: 'Software Engineering',
    shortName: 'Software Engineering',
    description:
      'Writing and changing software: API design, testing, code reviews, and refactoring without breaking things.',
    accent: '#1d4ed8',
  },
  {
    slug: 'system-design',
    name: 'System Design',
    shortName: 'System Design',
    description:
      'Making practical architecture decisions about data flow, queues, caching, reliability, and scale.',
    accent: '#334155',
  },
  {
    slug: 'cloud-computing',
    name: 'Cloud Computing',
    shortName: 'Cloud',
    description:
      'Cloud services, access control, networking, storage costs, and the trade-offs between providers.',
    accent: '#0369a1',
  },
  {
    slug: 'devops-cicd',
    name: 'DevOps & CI/CD',
    shortName: 'DevOps & CI/CD',
    description:
      'Automating builds and deployments, working with containers, and knowing when something goes wrong.',
    accent: '#15803d',
  },
  {
    slug: 'learning-journey',
    name: 'Learning Journey',
    shortName: 'Learning',
    description:
      'Things I’ve learned while studying, building projects, fixing bugs, and trying different approaches.',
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
