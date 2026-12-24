declare module "wordcloud" {
  interface WordCloudOptions {
    list: [string, number][];
    gridSize?: number;
    weightFactor?: number | ((weight: number) => number);
    fontFamily?: string;
    fontWeight?: string;
    color?: string | ((word: string, weight: number) => string);
    rotateRatio?: number;
    rotationSteps?: number;
    backgroundColor?: string;
    shrinkToFit?: boolean;
  }
  function WordCloud(element: HTMLCanvasElement | HTMLElement, options: WordCloudOptions): void;
  namespace WordCloud {
    function stop(): void;
  }
  export default WordCloud;
}
