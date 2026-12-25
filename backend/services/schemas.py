from pydantic import BaseModel, Field

__all__ = [
    'DigestData',
    'ImagesData',
    'IssueData',
]


class DigestData(BaseModel):
    highlights: list[dict] = Field(default_factory=list)
    commentary: list[dict] = Field(default_factory=list)


class ImagesData(BaseModel):
    intro: str | None = None
    highlights: list[dict] = Field(default_factory=list)
    commentary: list[dict] = Field(default_factory=list)


class IssueData(BaseModel):
    date: str
    page_count: int = 0
    pages: dict[str, dict] = Field(default_factory=dict)
    digest: DigestData | None = None
    images: ImagesData = Field(default_factory=ImagesData)

    @property
    def summary(self) -> str:
        first_page = self.pages.get('01')
        header = (
            f'# [{self.date}]({first_page["html_url"]})'
            if first_page
            else f'# {self.date}'
        )
        summary = f'{header}\n\n今日 {self.page_count} 版'
        for page in self.pages.values():
            summary += f'\n\n## [{page["title"]}]({page["html_url"]})\n'
            for article in page['articles']:
                summary += f'\n- [{article["title"]}]({article["url"]})'
        return summary
